# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Embeddings apart from the chat model: providers, dimensions, and documents kept inside."""

import importlib.util
import json

import httpx
import pytest

from qaechi.parser import config, doctor, llm
from qaechi.parser.pipeline import index
from qaechi.parser.pipeline.chunk import Chunk
from qaechi.parser.providers import embeddings, ollama


@pytest.fixture
def embed_server(monkeypatch):
    """A fake Ollama /api/embed. `dims` is the vector length it returns."""
    monkeypatch.setenv("QAECHI_EMBEDDING_PROVIDER", "ollama")
    bodies: list[dict] = []
    seen_urls: list[str] = []

    def install(dims=1024, status=200):
        def handler(request):
            body = json.loads(request.content)
            bodies.append(body)
            if status != 200:
                return httpx.Response(status, json={"error": "model not found"})
            vectors = [[float(len(t)), 1.0] + [0.0] * (dims - 2) for t in body["input"]]
            return httpx.Response(200, json={"embeddings": vectors})

        def client(timeout=None, url=None):
            seen_urls.append(url)
            return httpx.Client(base_url=url or "http://x", transport=httpx.MockTransport(handler))

        monkeypatch.setattr(ollama, "_client", client)
        return bodies, seen_urls

    return install


@pytest.fixture
def langchain_installed(monkeypatch):
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a: object() if name == "langchain_openai" else real(name, *a))


def test_defaults_follow_the_provider(monkeypatch):
    assert (config.embedding_model(), config.embedding_dim()) == ("text-embedding-3-small", 768)
    monkeypatch.setenv("QAECHI_EMBEDDING_PROVIDER", "ollama")
    assert (config.embedding_model(), config.embedding_dim()) == ("bge-m3", 1024)
    monkeypatch.setenv("QAECHI_EMBEDDING_MODEL", "qwen3-embedding:0.6b")
    monkeypatch.setenv("QAECHI_EMBEDDING_DIM", "512")
    assert (config.embedding_model(), config.embedding_dim()) == ("qwen3-embedding:0.6b", 512)


def test_key_falls_back_to_openai(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-chat")
    assert config.embedding_api_key() == "sk-chat"
    monkeypatch.setenv("QAECHI_EMBEDDING_API_KEY", "sk-embed")
    assert config.embedding_api_key() == "sk-embed"


def test_ollama_embeds_in_batches_without_cutting(embed_server, monkeypatch):
    bodies, urls = embed_server()
    monkeypatch.setenv("QAECHI_EMBEDDING_BASE_URL", "http://gpu-box:11434/")
    vectors = llm.embed([f"chunk {i}" for i in range(embeddings.BATCH + 1)])
    assert len(vectors) == embeddings.BATCH + 1 and len(vectors[0]) == 1024
    assert [len(b["input"]) for b in bodies] == [embeddings.BATCH, 1]
    assert bodies[0]["model"] == "bge-m3" and bodies[0]["truncate"] is False
    assert "dimensions" not in bodies[0]  # only sent when QAECHI_EMBEDDING_DIM is set
    assert urls[0] == "http://gpu-box:11434"


def test_dimensions_are_sent_when_set_and_checked_on_every_call(embed_server, monkeypatch):
    bodies, _ = embed_server(dims=1024)
    monkeypatch.setenv("QAECHI_EMBEDDING_DIM", "768")
    with pytest.raises(embeddings.DimensionMismatch, match="QAECHI_EMBEDDING_DIM=1024"):
        llm.embed(["a"])
    assert bodies[0]["dimensions"] == 768


def test_local_chat_with_default_embeddings_keeps_documents_inside(monkeypatch,
                                                                     langchain_installed):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert embeddings.blocked_reason() is None and index.available()

    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    assert "chat model is local" in embeddings.blocked_reason()
    assert not index.available()

    monkeypatch.setenv("QAECHI_EMBEDDING_PROVIDER", "openai")  # an explicit choice is allowed
    assert index.available()
    monkeypatch.setenv("QAECHI_EMBEDDING_PROVIDER", "ollama")
    assert index.available()


def test_openai_embeddings_need_a_key(monkeypatch, langchain_installed):
    assert "not set up" in embeddings.blocked_reason()
    monkeypatch.setenv("QAECHI_EMBEDDING_PROVIDER", "voyage")
    assert "not one of openai, ollama" in embeddings.blocked_reason()


def test_index_and_search_with_local_embeddings(embed_server, monkeypatch):
    embed_server(dims=4)
    monkeypatch.setenv("QAECHI_EMBEDDING_DIM", "4")
    store = index.MemoryIndex()
    chunks = [Chunk(ord=0, content="short", page_no=1), Chunk(ord=1, content="a longer one", page_no=1)]
    assert store.store("doc", chunks) == 2
    assert store.has("doc")
    assert store.search("doc", "query", top_k=1)


def test_doctor_measures_local_embeddings(embed_server, monkeypatch):
    monkeypatch.setenv("QAECHI_RETRIEVE", "1")
    embed_server(dims=1024)
    c = doctor.retrieval()
    assert c.state == "ok" and "1024 dimensions, matches" in c.summary

    embed_server(dims=768)
    c = doctor.retrieval()
    assert c.state == "fail" and "QAECHI_EMBEDDING_DIM=768" in c.hint

    embed_server(status=404)
    c = doctor.retrieval()
    assert (c.state, c.hint) == ("fail", "ollama pull bge-m3")


def test_doctor_retrieval_off_and_blocked(monkeypatch):
    assert doctor.retrieval().state == "off"
    monkeypatch.setenv("QAECHI_RETRIEVE", "1")
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    c = doctor.retrieval()
    assert c.state == "warn" and c.summary == "on, but every chunk is sent instead"


def test_cache_key_names_a_local_embeddings_provider(tmp_path, monkeypatch):
    from qaechi.parser import cache
    from qaechi.parser.schemas import JobRequest

    path = tmp_path / "doc.txt"
    path.write_text("Party: Acme", encoding="utf-8")
    req = JobRequest(document_id="d", source="doc.txt", doc_type="contract")
    monkeypatch.setenv("QAECHI_RETRIEVE", "1")
    monkeypatch.setenv("QAECHI_EMBEDDING_DIM", "1024")
    monkeypatch.setenv("QAECHI_EMBEDDING_MODEL", "bge-m3")
    remote = cache.key_for(str(path), req, None)
    monkeypatch.setenv("QAECHI_EMBEDDING_PROVIDER", "openai")
    assert cache.key_for(str(path), req, None) == remote  # naming the default changes nothing
    monkeypatch.setenv("QAECHI_EMBEDDING_PROVIDER", "ollama")
    assert cache.key_for(str(path), req, None) != remote
