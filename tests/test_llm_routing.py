# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Cache keys and call limits that depend on the provider and the server."""

import threading
import time

import pytest

from qaechi.parser import cache, config, ratelimit
from qaechi.parser.schemas import JobRequest


@pytest.fixture
def key(tmp_path):
    path = tmp_path / "doc.txt"
    path.write_text("Party: Acme", encoding="utf-8")
    req = JobRequest(document_id="d", source="doc.txt", doc_type="contract")
    return lambda: cache.key_for(str(path), req, None)


def test_public_endpoint_drops_secrets():
    assert config.public_endpoint("https://user:pw@gw.example.com:8443/v1/?key=abc") == \
        "https://gw.example.com:8443/v1"
    assert config.public_endpoint(None) is None


def test_cache_key_names_the_provider_server_and_thinking(key, monkeypatch):
    default = key()
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "openai")
    assert key() == default  # the default setup keeps its keys

    monkeypatch.setenv("OPENAI_BASE_URL", "https://gw.example.com/v1")
    gateway = key()
    assert gateway != default
    monkeypatch.setenv("OPENAI_BASE_URL", "https://me:secret@gw.example.com/v1/?k=1")
    assert key() == gateway  # user, password and query are not part of the key

    monkeypatch.delenv("OPENAI_BASE_URL")
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("QAECHI_LLM_MODEL", "gpt-4o-mini")  # same name, other provider
    local = key()
    assert local != default
    monkeypatch.setenv("QAECHI_OLLAMA_URL", "http://gpu-box:11434")
    assert key() != local
    monkeypatch.setenv("QAECHI_LLM_THINK", "on")
    other = key()
    monkeypatch.setenv("QAECHI_LLM_THINK", "off")
    assert key() != other


class Refuse:
    backend = "test"

    def try_acquire(self, model, tokens):
        raise AssertionError("Ollama calls must not use the RPM/TPM buckets")

    def pause(self, model, seconds):
        pass


def test_buckets_are_per_provider_and_ollama_skips_them():
    seen = []

    class Record(Refuse):
        def try_acquire(self, model, tokens):
            seen.append(model)
            return 0

    ratelimit.set_limiter(Record())
    try:
        ratelimit.call(lambda: 1, kind="chat", model="m", chars=1, provider="azure")
        assert seen == ["azure:m"]
        ratelimit.set_limiter(Refuse())
        assert ratelimit.call(lambda: 2, kind="chat", model="m", chars=1, provider="ollama") == 2
    finally:
        ratelimit.set_limiter(None)


@pytest.mark.parametrize("size", [1, 2])
def test_ollama_calls_wait_for_a_free_slot(monkeypatch, size):
    monkeypatch.setenv("QAECHI_OLLAMA_CONCURRENCY", str(size))
    running, peak, lock = [0], [0], threading.Lock()

    def work():
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.05)
        with lock:
            running[0] -= 1

    threads = [threading.Thread(target=ratelimit.call, args=(work,),
                                kwargs={"kind": "chat", "model": "m", "chars": 1,
                                        "provider": "ollama"}) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == size


def test_a_long_wait_for_ollama_fails(monkeypatch):
    monkeypatch.setattr(config, "llm_max_wait_seconds", lambda: 0.01)
    slot = ratelimit._ollama_slot()
    slot.acquire()
    try:
        with pytest.raises(ratelimit.RateLimitExceeded, match="QAECHI_OLLAMA_CONCURRENCY"):
            ratelimit.call(lambda: 1, kind="chat", model="m", chars=1, provider="ollama")
    finally:
        slot.release()
