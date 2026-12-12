# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Embeddings for retrieval, set apart from the chat model.

    QAECHI_EMBEDDING_PROVIDER   openai (default) | ollama
    QAECHI_EMBEDDING_BASE_URL   unset: OPENAI_BASE_URL for openai, QAECHI_OLLAMA_URL for ollama
    QAECHI_EMBEDDING_API_KEY    unset: OPENAI_API_KEY
    QAECHI_EMBEDDING_MODEL      text-embedding-3-small | bge-m3
    QAECHI_EMBEDDING_DIM        768 | 1024

Indexing and search must use one model and one dimension, so every vector is checked
against QAECHI_EMBEDDING_DIM. A wrong length fails the call instead of filling the index
with vectors that cannot be compared.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Sequence
from typing import Any, Protocol

from .. import config
from . import report_usage
from .check import Check

BATCH = 64


class UnknownEmbeddingProvider(ValueError):
    error_code = "invalid_request"


class DimensionMismatch(RuntimeError):
    error_code = "invalid_request"


class Embedder(Protocol):
    name: str

    def model(self) -> str: ...

    def available(self) -> bool: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Vectors in input order, each QAECHI_EMBEDDING_DIM long."""


def get() -> Embedder:
    name = config.embedding_provider()
    if name == "openai":
        return OpenAIEmbedder()
    if name == "ollama":
        return OllamaEmbedder()
    raise UnknownEmbeddingProvider(f"QAECHI_EMBEDDING_PROVIDER={name} is not one of "
                                   f"{', '.join(config.EMBEDDING_PROVIDERS)}")


def checked(vectors: list[list[float]], model: str) -> list[list[float]]:
    want = config.embedding_dim()
    for v in vectors:
        if len(v) != want:
            raise DimensionMismatch(
                f"{model} returns {len(v)} dimensions, but QAECHI_EMBEDDING_DIM is {want}. "
                f"Set QAECHI_EMBEDDING_DIM={len(v)} and index again.")
    return vectors


class OpenAIEmbedder:
    name = "openai"

    def model(self) -> str:
        return config.embedding_model()

    def available(self) -> bool:
        return (config.embedding_api_key() is not None
                and importlib.util.find_spec("langchain_openai") is not None)

    def _client(self) -> Any:
        from langchain_openai import OpenAIEmbeddings

        extra: dict[str, Any] = {}
        if config.embedding_base_url():
            extra["base_url"] = config.embedding_base_url()
        if config.embedding_api_key():
            extra["api_key"] = config.embedding_api_key()
        return OpenAIEmbeddings(model=self.model(), dimensions=config.embedding_dim(),
                                timeout=config.llm_timeout_seconds(),
                                max_retries=config.llm_max_retries(), **extra)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return checked(self._client().embed_documents(list(texts)), self.model())


class OllamaEmbedder:
    name = "ollama"

    def __init__(self, timeout: float | None = None) -> None:
        self.timeout = timeout

    def model(self) -> str:
        return config.embedding_model()

    def url(self) -> str:
        return config.embedding_base_url() or config.ollama_url()

    def available(self) -> bool:
        return importlib.util.find_spec("httpx") is not None

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        from . import ollama

        out: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            body: dict[str, Any] = {
                "model": self.model(),
                "input": list(texts[start:start + BATCH]),
                # Fail on a chunk longer than the model's context instead of embedding its start.
                "truncate": False,
                "keep_alive": config.ollama_keep_alive(),
            }
            if config.embedding_dim_set():
                body["dimensions"] = config.embedding_dim()  # models that can shorten vectors
            reply = ollama._post("/api/embed", body, self.timeout, self.url())
            report_usage(reply.get("prompt_eval_count") or 0)
            out.extend(reply.get("embeddings") or [])
        if len(out) != len(texts):
            raise ollama.OllamaError(f"{self.model()} returned {len(out)} vectors for "
                                     f"{len(texts)} texts")
        return checked(out, self.model())


def blocked_reason() -> str | None:
    """Why retrieval cannot run now, or None when it can."""
    try:
        embedder = get()
    except UnknownEmbeddingProvider as exc:
        return str(exc)
    if not embedder.available():
        return (f"embeddings are not set up for {embedder.name} (OPENAI_API_KEY or "
                "QAECHI_EMBEDDING_API_KEY, and the llm extra)" if embedder.name == "openai"
                else "embeddings need httpx")
    if (config.llm_provider() != "openai" and embedder.name == "openai"
            and not config.embedding_provider_set()):
        # A local chat model says documents stay inside. Default embeddings would send every chunk out.
        return ("the chat model is local, but embeddings would go to an OpenAI-compatible API. "
                "Set QAECHI_EMBEDDING_PROVIDER=ollama, or =openai to allow it")
    return None


def check(timeout: float) -> Check:
    """The `Retrieval` line of `doctor`. Measures the dimension with Ollama, which is free."""
    if not config.retrieve_enabled():
        return Check("Retrieval", "off", "")
    reason = blocked_reason()
    if reason:
        return Check("Retrieval", "warn", "on, but every chunk is sent instead", reason)
    embedder = get()
    head = f"{embedder.name}  {embedder.model()}"
    if embedder.name != "ollama":
        return Check("Retrieval", "ok", f"{head}  {config.embedding_dim()} dimensions "
                     "(checked on each call; not measured here to avoid a billed call)")
    from . import ollama

    try:
        (vector,) = OllamaEmbedder(timeout).embed(["dimension check"])
    except DimensionMismatch as exc:
        return Check("Retrieval", "fail", head, str(exc))
    except ollama.OllamaError as exc:
        hint = f"ollama pull {embedder.model()}" if exc.reason == "no_model" else ""
        return Check("Retrieval", "fail", f"{head}  {exc}" if not hint else
                     f"{head}  not downloaded", hint)
    return Check("Retrieval", "ok", f"{head}  {len(vector)} dimensions, matches "
                 "QAECHI_EMBEDDING_DIM")
