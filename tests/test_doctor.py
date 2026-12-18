# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""`qaechi-parser doctor` with fake servers. No check may send a prompt."""

import importlib.util

import httpx
import pytest

from qaechi.parser import cli, doctor
from qaechi.parser.providers import ollama
from qaechi.parser.providers.check import Check


@pytest.fixture
def ollama_server(monkeypatch):
    """A fake Ollama. Pass the /api/show reply, or an httpx.Response for an error."""
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    ollama.reset_for_tests()
    paths: list[str] = []

    def install(show):
        def handler(request):
            paths.append(request.url.path)
            if isinstance(show, httpx.Response):
                return show
            return httpx.Response(200, json=show)

        monkeypatch.setattr(ollama, "_client", lambda *_: httpx.Client(
            base_url="http://ollama.test", transport=httpx.MockTransport(handler)))
        return paths

    yield install
    ollama.reset_for_tests()


def show(context=262_144, capabilities=("completion", "tools", "thinking")):
    return {"model_info": {"qwen3.context_length": context}, "capabilities": list(capabilities)}


@pytest.fixture
def openai_server(monkeypatch):
    """A fake OpenAI-compatible /models, with langchain_openai treated as installed."""
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a: object() if name == "langchain_openai" else real(name, *a))
    calls: list[str] = []

    def install(response):
        def fake_get(url, headers=None, timeout=None):
            calls.append(url)
            if isinstance(response, Exception):
                raise response
            return response

        monkeypatch.setattr(httpx, "get", fake_get)
        return calls

    return install


def test_ollama_ok_reports_context_and_thinking(ollama_server, monkeypatch):
    paths = ollama_server(show())
    monkeypatch.setenv("QAECHI_OLLAMA_MAX_CTX", "32768")
    c = doctor.llm()
    assert c == Check("LLM", "ok", "ollama  qwen3.8:27b  32K context (model 256K, "
                      "QAECHI_OLLAMA_MAX_CTX), thinking off")
    assert paths == ["/api/show"]  # nothing sent to /api/chat


def test_ollama_missing_model_says_what_to_pull(ollama_server):
    ollama_server(httpx.Response(404, json={"error": "model not found"}))
    c = doctor.llm()
    assert (c.state, c.hint) == ("fail", "ollama pull qwen3.8:27b")


def test_ollama_down(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    ollama.reset_for_tests()

    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr(ollama, "_client", lambda *_: httpx.Client(
        base_url="http://ollama.test", transport=httpx.MockTransport(refuse)))
    c = doctor.llm()
    assert c.state == "fail" and "cannot reach http://localhost:11434" in c.summary
    assert "ollama serve" in c.hint


def test_thinking_asked_of_a_model_without_it_is_a_warning(ollama_server, monkeypatch):
    ollama_server(show(capabilities=("completion",)))
    monkeypatch.setenv("QAECHI_LLM_THINK", "high")
    c = doctor.llm()
    assert c.state == "warn" and "QAECHI_LLM_THINK=high is ignored" in c.hint


def test_openai_without_key_is_off_and_points_to_local_ollama(monkeypatch):
    monkeypatch.setattr(doctor, "_local_ollama", lambda timeout: True)
    c = doctor.llm()
    assert c.state == "off"
    assert "QAECHI_LLM_PROVIDER=ollama" in c.hint and "localhost:11434" in c.hint


def test_openai_key_and_model_checked_by_listing_models(openai_server, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    calls = openai_server(httpx.Response(200, json={"data": [{"id": "gpt-4o-mini"}]}))
    assert doctor.llm().state == "ok"
    assert calls == ["https://api.openai.com/v1/models"]

    monkeypatch.setenv("QAECHI_LLM_MODEL", "gemini-3.8-flash")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
    openai_server(httpx.Response(200, json={"data": [{"id": "models/gemini-3.8-flash"}]}))
    assert doctor.llm().state == "ok"

    monkeypatch.setenv("QAECHI_LLM_MODEL", "gpt-99")
    c = doctor.llm()
    assert c.state == "fail" and "not offered" in c.summary


@pytest.mark.parametrize("response, state, text", [
    (httpx.Response(401), "fail", "refused the key"),
    (httpx.Response(404), "warn", "does not list models"),
    (httpx.ConnectError("refused"), "fail", "cannot reach"),
])
def test_openai_server_problems(openai_server, monkeypatch, response, state, text):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    openai_server(response)
    c = doctor.llm()
    assert c.state == state and text in c.summary


def test_unknown_provider_and_retrieval_with_a_local_model(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "olama")
    monkeypatch.setenv("QAECHI_RETRIEVE", "1")
    assert doctor.llm().state == "fail"
    assert doctor.retrieval().state == "warn"


def test_command_prints_lines_and_exits_2_on_a_failure(ollama_server, capsys):
    ollama_server(httpx.Response(404, json={"error": "model not found"}))
    assert cli.main(["doctor"]) == 2
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("LLM        fail  ollama  qwen3.8:27b")
    assert out[1].strip() == "ollama pull qwen3.8:27b"
    assert [line.split()[0] for line in out if not line.startswith(" ")] == [
        "LLM", "Retrieval", "Masking", "Stored", "Source", "Cache", "Rate"]


def test_command_exits_0_when_nothing_fails(capsys, monkeypatch):
    monkeypatch.setattr(doctor, "_local_ollama", lambda timeout: False)
    assert cli.main(["doctor"]) == 0


def test_start_log_skips_stub_mode_and_never_raises(monkeypatch, caplog):
    started = []
    monkeypatch.setattr(doctor.threading, "Thread",
                        lambda target, **_: type("T", (), {"start": lambda self: started.append(
                            target) or target()})())
    doctor.log_at_start()
    assert started == []  # openai without a key: stub mode by choice, no network

    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    monkeypatch.setattr(doctor, "llm", lambda: Check("LLM", "fail", "ollama  m  cannot reach x",
                                                       "ollama serve"))
    with caplog.at_level("WARNING", logger="qaechi.parser.doctor"):
        doctor.log_at_start()
    assert "model check: fail ollama  m  cannot reach x (ollama serve)" in caplog.text

    monkeypatch.setattr(doctor, "llm", lambda: 1 / 0)
    doctor.log_at_start()  # a broken check is logged, not raised


def test_start_log_checks_retrieval_when_it_is_on(monkeypatch, caplog):
    monkeypatch.setattr(doctor.threading, "Thread",
                        lambda target, **_: type("T", (), {"start": lambda self: target()})())
    monkeypatch.setenv("QAECHI_RETRIEVE", "1")
    monkeypatch.setattr(doctor, "retrieval", lambda: Check(
        "Retrieval", "fail", "ollama  bge-m3", "Set QAECHI_EMBEDDING_DIM=1024 and index again."))
    with caplog.at_level("WARNING", logger="qaechi.parser.doctor"):
        doctor.log_at_start()
    assert "retrieval check: fail ollama  bge-m3 (Set QAECHI_EMBEDDING_DIM=1024" in caplog.text
    assert "model check" not in caplog.text  # stub mode: no model line
