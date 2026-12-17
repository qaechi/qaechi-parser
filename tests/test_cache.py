# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import time

import pytest
from fastapi.testclient import TestClient

from qaechi.parser import cache, config, parse, redisconn, store
from qaechi.parser.pipeline import nodes
from qaechi.parser.registry import ParseOutput
from qaechi.parser.schemas import FieldValue, Provenance


@pytest.fixture
def cache_on(monkeypatch):
    monkeypatch.setenv("QAECHI_CACHE", "on")


@pytest.fixture
def parser_calls(monkeypatch):
    calls = []
    real = nodes.ex.run_parser

    def counting(spec, doc):
        calls.append(doc.document_id)
        return real(spec, doc)

    monkeypatch.setattr(nodes.ex, "run_parser", counting)
    return calls


@pytest.fixture
def fake_llm(monkeypatch):
    """Model-based extraction without a model: a fixed answer with a quote."""
    calls = []

    def run_llm(document_id, fields, lines, chunks, masking=None):
        calls.append(document_id)
        prov = Provenance(document_id=document_id, quote="Party: Acme Corp", page=1)
        return ParseOutput(fields={"party": FieldValue(value="Acme Corp", confidence=0.9,
                                                       provenance=prov)})

    monkeypatch.setattr(config, "llm_available", lambda role="extract": True)
    monkeypatch.setattr(nodes.ex, "run_llm", run_llm)
    monkeypatch.setattr(nodes, "grade", lambda out, ctx, masking=None: "yes")
    return calls


def test_off_by_default(ledger_csv, parser_calls):
    first = parse(str(ledger_csv), "ledger", lines=True)
    second = parse(str(ledger_csv), "ledger", lines=True)
    assert len(parser_calls) == 2
    assert not any(n.startswith("cache:") for n in first.notes + second.notes)
    assert cache.backend_name() == "off"


def test_same_file_and_request_is_reused(cache_on, ledger_csv, parser_calls):
    first = parse(str(ledger_csv), "ledger", lines=True, document_id="a")
    second = parse(str(ledger_csv), "ledger", lines=True, document_id="b")
    assert parser_calls == ["a"]
    assert second.id != first.id
    assert second.document_id == "b"
    assert second.total.value == first.total.value == 1_225_000
    # Provenance points at the caller's document, not the one that filled the cache.
    assert second.total.provenance.document_id == "b"
    assert all(ln.amount.provenance.document_id == "b" for ln in second.lines)
    assert second.notes[-1].startswith(f"cache: reused result {first.id}")
    assert not any(n.startswith("cache:") for n in first.notes)


def test_content_not_name_decides(cache_on, ledger_csv, tmp_path, parser_calls):
    parse(str(ledger_csv), "ledger", lines=True)
    copy = tmp_path / "copy" / "ledger.csv"
    copy.parent.mkdir()
    copy.write_bytes(ledger_csv.read_bytes())
    parse(str(copy), "ledger", lines=True)
    assert len(parser_calls) == 1

    copy.write_text(ledger_csv.read_text(encoding="utf-8").replace("30000", "30001"),
                    encoding="utf-8")
    assert parse(str(copy), "ledger", lines=True).lines[1].amount.value == 30001
    assert len(parser_calls) == 2


def test_request_options_are_part_of_the_key(cache_on, ledger_csv, parser_calls):
    parse(str(ledger_csv), "ledger", lines=True)
    parse(str(ledger_csv), "ledger", lines=True, period="2026-01")
    parse(str(ledger_csv), "ledger", lines=True, fields=[{"name": "vendor"}])
    assert len(parser_calls) == 3


def test_model_change_misses(cache_on, monkeypatch, tmp_path, fake_llm):
    doc = tmp_path / "contract.txt"
    doc.write_text("Party: Acme Corp\n", encoding="utf-8")
    fields = [{"name": "party"}]
    parse(str(doc), "contract", fields=fields)
    hit = parse(str(doc), "contract", fields=fields, document_id="again")
    assert len(fake_llm) == 1
    assert hit.fields["party"].value == "Acme Corp"
    assert hit.fields["party"].provenance.document_id == "again"
    assert hit.route == "llm"

    monkeypatch.setenv("QAECHI_LLM_MODEL", "another-model")
    parse(str(doc), "contract", fields=fields)
    assert len(fake_llm) == 2


def test_stub_results_are_not_cached(cache_on, tmp_path):
    doc = tmp_path / "x.txt"
    doc.write_text("hello", encoding="utf-8")
    parse(str(doc), "unknown-type", fields=[{"name": "a"}])
    assert parse(str(doc), "unknown-type", fields=[{"name": "a"}]).stub
    assert len(cache.get_cache()._items) == 0


def test_ttl_expires(monkeypatch, ledger_csv):
    mem = cache.MemoryCache(max_entries=2)
    result = parse(str(ledger_csv), "ledger", lines=True)
    mem.put("k", result, ttl_seconds=10)
    assert mem.get("k") is not None
    later = time.monotonic() + 11
    monkeypatch.setattr(cache.time, "monotonic", lambda: later)
    assert mem.get("k") is None


def test_memory_cache_is_bounded(ledger_csv):
    mem = cache.MemoryCache(max_entries=2)
    result = parse(str(ledger_csv), "ledger", lines=True)
    for key in ("a", "b", "c"):
        mem.put(key, result, ttl_seconds=60)
    assert mem.get("a") is None and mem.get("c") is not None


def test_cache_errors_do_not_fail_the_job(cache_on, ledger_csv, parser_calls):
    class Broken:
        backend = "broken"

        def get(self, key):
            raise ConnectionError("down")

        def put(self, key, result, ttl_seconds):
            raise ConnectionError("down")

    cache.set_cache(Broken())
    assert parse(str(ledger_csv), "ledger", lines=True).total.value == 1_225_000
    assert parse(str(ledger_csv), "ledger", lines=True).total.value == 1_225_000
    assert len(parser_calls) == 2


def test_hits_and_misses_are_counted(cache_on, metrics, ledger_csv):
    parse(str(ledger_csv), "ledger", lines=True)
    parse(str(ledger_csv), "ledger", lines=True)
    counts = {p.attributes["outcome"]: p.value for p in metrics("qaechi.cache.lookups")}
    assert counts == {"miss": 1, "hit": 1}


def test_redis_backend(cache_on, monkeypatch, ledger_csv, parser_calls):
    fakeredis = pytest.importorskip("fakeredis")
    url = "redis://cache-test:6379/0"
    fake = fakeredis.FakeRedis()
    redisconn.set_client(url, fake)
    monkeypatch.setenv("QAECHI_REDIS_URL", url)
    monkeypatch.setenv("QAECHI_CACHE_TTL_SECONDS", "120")
    try:
        assert cache.backend_name() == "redis"
        parse(str(ledger_csv), "ledger", lines=True)
        second = parse(str(ledger_csv), "ledger", lines=True)
        assert len(parser_calls) == 1
        assert second.notes[-1].startswith("cache: reused result")
        (key,) = fake.keys(cache.REDIS_PREFIX + "*")
        assert 0 < fake.ttl(key) <= 120
    finally:
        redisconn.set_client(url, None)


def test_store_with_cache_methods_is_used(cache_on, ledger_csv, parser_calls):
    class CachingStore(store.MemoryStore):
        backend = "custom"

        def __init__(self):
            super().__init__()
            self.entries = {}

        def cache_get(self, key):
            return self.entries.get(key)

        def cache_put(self, key, result, ttl_seconds):
            self.entries[key] = result

    custom = CachingStore()
    store.set_store(custom)
    assert cache.backend_name() == "custom"
    parse(str(ledger_csv), "ledger", lines=True)
    parse(str(ledger_csv), "ledger", lines=True)
    assert len(custom.entries) == 1 and len(parser_calls) == 1


def test_jobs_through_the_api(cache_on, monkeypatch, ledger_csv, parser_calls):
    from qaechi.parser.api import create_app

    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    auth = {"X-Internal-Token": "test-token"}
    c = TestClient(create_app())
    assert c.get("/health").json()["cache"] == "memory"
    ids = []
    for doc in ("first", "second"):
        job = c.post("/jobs", headers=auth, json={
            "documentId": doc, "source": ledger_csv.name, "docType": "ledger",
            "lines": True}).json()
        done = c.get(f"/jobs/{job['jobId']}", headers=auth).json()
        assert done["status"] == "succeeded"
        ids.append(done["resultId"])
    second = c.get(f"/results/{ids[1]}", headers=auth).json()
    assert second["documentId"] == "second"
    assert second["notes"][-1].startswith("cache: reused result")
    assert parser_calls == ["first"]
