# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Result cache: the same file with the same request is not extracted twice.

Off unless QAECHI_CACHE=on. The key is a SHA-256 over

  - the file content (not its name or document ID, so a re-upload still hits)
  - docType, the requested fields, `lines`, `period` and `sourceKind`
  - the extractor that would run: the parser and its version, or the model, prompt version
    and the retrieval settings, and for a PDF or image with QAECHI_OCR on, the OCR engine,
    its version, languages, DPI and page limit
  - the qaechi-parser version, so an upgrade never serves results from older code

Where entries live, first match wins:

  QAECHI_REDIS_URL set       Redis, shared by every process ([redis] extra)
  QAECHI_DATABASE_URL set    the same database as jobs and results (`qaechi_cache`)
  neither                    in this process's memory, bounded by QAECHI_CACHE_MAX_ENTRIES

Entries expire after QAECHI_CACHE_TTL_SECONDS. A cache error never fails a job: the
lookup counts as a miss and the job runs as usual.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from typing import TYPE_CHECKING, Any, Protocol

from . import __version__, config, telemetry
from .schemas import Extraction, FieldValue, JobRequest
from .store import get_store

if TYPE_CHECKING:
    from .registry import ParserSpec

log = logging.getLogger(__name__)

KEY_VERSION = 1
REDIS_PREFIX = "qaechi:cache:"


class Cache(Protocol):
    backend: str

    def get(self, key: str) -> Extraction | None: ...

    def put(self, key: str, result: Extraction, ttl_seconds: int) -> None: ...


class MemoryCache:
    backend = "memory"

    def __init__(self, max_entries: int | None = None) -> None:
        self._lock = threading.Lock()
        self._items: OrderedDict[str, tuple[float, Extraction]] = OrderedDict()
        self._max = max_entries or config.cache_max_entries()

    def get(self, key: str) -> Extraction | None:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            if item[0] <= time.monotonic():
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return item[1]

    def put(self, key: str, result: Extraction, ttl_seconds: int) -> None:
        with self._lock:
            self._items[key] = (time.monotonic() + ttl_seconds, result)
            self._items.move_to_end(key)
            while len(self._items) > self._max:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


class RedisCache:
    backend = "redis"

    def __init__(self, client: Any) -> None:
        self._r = client

    def get(self, key: str) -> Extraction | None:
        raw = self._r.get(REDIS_PREFIX + key)
        return Extraction.model_validate_json(raw) if raw else None

    def put(self, key: str, result: Extraction, ttl_seconds: int) -> None:
        self._r.set(REDIS_PREFIX + key, result.model_dump_json(by_alias=True), ex=ttl_seconds)


class StoreCache:
    """Entries in the job/result database. The store needs `cache_get` and `cache_put`."""

    def __init__(self, store: Any) -> None:
        self._store = store
        self.backend = getattr(store, "backend", type(store).__name__)

    def get(self, key: str) -> Extraction | None:
        return self._store.cache_get(key)

    def put(self, key: str, result: Extraction, ttl_seconds: int) -> None:
        self._store.cache_put(key, result, ttl_seconds)


_memory: MemoryCache | None = None
_override: Cache | None = None
_lock = threading.Lock()


def set_cache(cache: Cache | None) -> None:
    """Replace the cache backend. None goes back to the one chosen from the environment."""
    global _override
    _override = cache


def reset_for_tests() -> None:
    global _memory, _override
    with _lock:
        _memory = None
        _override = None


def get_cache() -> Cache | None:
    """The active cache, or None when QAECHI_CACHE is off."""
    global _memory
    if not config.cache_enabled():
        return None
    if _override is not None:
        return _override
    if config.redis_url():
        from . import redisconn

        return RedisCache(redisconn.client())
    current = get_store()
    if hasattr(current, "cache_get") and hasattr(current, "cache_put"):
        return StoreCache(current)
    with _lock:
        if _memory is None:
            _memory = MemoryCache()
        return _memory


def backend_name() -> str:
    try:
        current = get_cache()
    except Exception:  # noqa: BLE001 - /health must not fail on a cache setting
        return "error"
    return "off" if current is None else current.backend


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _field_key(spec: Any) -> dict[str, Any]:
    # `sensitive` is left out when false, so keys made before it existed stay valid.
    data = spec.model_dump(mode="json", by_alias=True)
    if not data.get("sensitive"):
        data.pop("sensitive", None)
    return data


def key_for(path: str, req: JobRequest, spec: ParserSpec | None) -> str:
    from .pipeline.prompts import PROMPT_VERSION

    if spec is not None:
        extractor: dict[str, Any] = {"parser": spec.name, "version": spec.version}
    else:
        extractor = {"model": config.llm_model(), "prompt": PROMPT_VERSION,
                     "retrieve": config.retrieve_enabled(), "rewrite": config.rewrite_enabled()}
        # The same model name on another server or provider can be another build of it.
        # Each part is left out at its default, so keys from the default OpenAI setup stay valid.
        if config.llm_provider() != "openai":
            extractor["provider"] = config.llm_provider()
        if config.llm_endpoint():
            extractor["endpoint"] = config.llm_endpoint()
        if config.llm_provider() == "ollama" and config.llm_think() != "off":
            extractor["think"] = config.llm_think()
        if config.llm_provider() == "anthropic":
            extractor["effort"] = config.llm_effort()
        if config.grade_separate():
            # The grade decides whether extraction runs again, so its model is part of the result.
            grade: dict[str, Any] = {"provider": config.llm_provider("grade"),
                                     "model": config.llm_model("grade")}
            if config.llm_endpoint("grade"):
                grade["endpoint"] = config.llm_endpoint("grade")
            if config.llm_provider("grade") == "anthropic":
                grade["effort"] = config.llm_effort()
            extractor["grade"] = grade
        if config.retrieve_enabled():
            extractor.update(embedding=config.embedding_model(), dim=config.embedding_dim(),
                             min_chars=config.retrieve_min_chars(),
                             min_score=config.search_min_score())
            if config.embedding_provider() != "openai":
                extractor["embeddingProvider"] = config.embedding_provider()
            if config.embedding_endpoint():
                extractor["embeddingEndpoint"] = config.embedding_endpoint()
        if path.lower().endswith((".html", ".htm", ".xhtml", ".mhtml", ".mht")):
            extractor["htmlMain"] = config.html_main()
        # Both change what the model reads or what the result says. Left out at the default.
        if config.hidden_text() != "drop":
            extractor["hiddenText"] = config.hidden_text()
        if not config.instruction_check():
            extractor["instructionCheck"] = False
        if config.mask_for_model() != "off":
            extractor["maskForModel"] = config.mask_for_model()
            extractor["maskKinds"] = sorted(set(config.mask_kinds()))
        from .pipeline.ocr import OcrSettings, is_image

        ocr = OcrSettings.from_config()
        if ocr is not None and (is_image(path) or path.lower().endswith(".pdf")):
            extractor["ocr"] = ocr.cache_key()
    material = {
        "v": KEY_VERSION,
        "qaechi": __version__,
        "content": file_sha256(path),
        "docType": req.doc_type,
        "fields": [_field_key(f) for f in req.fields],
        "lines": req.lines,
        "period": req.period,
        "sourceKind": req.source_kind,
        "extractor": extractor,
    }
    if config.mask_output():
        # Stored results are covered, so a key without it would hand back uncovered quotes.
        material["maskOutput"] = sorted(set(config.mask_output()))
    blob = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def lookup(cache: Cache, key: str) -> Extraction | None:
    try:
        found = cache.get(key)
    except Exception:  # noqa: BLE001 - a cache outage must not fail extraction
        log.warning("result cache lookup failed, extracting as usual", exc_info=True)
        telemetry.record_cache("error")
        return None
    telemetry.record_cache("hit" if found is not None else "miss")
    return found


def store(cache: Cache, key: str, result: Extraction) -> None:
    if result.stub:
        return  # nothing was read; never reuse it
    try:
        cache.put(key, result, config.cache_ttl_seconds())
    except Exception:  # noqa: BLE001
        log.warning("result cache write failed", exc_info=True)


def _rebind(fv: FieldValue | None, document_id: str) -> FieldValue | None:
    if fv is None or fv.provenance is None:
        return fv
    return fv.model_copy(update={
        "provenance": fv.provenance.model_copy(update={"document_id": document_id})})


def reuse(cached: Extraction, *, result_id: str, job_id: str | None, document_id: str,
          created_at: Any, source_url: str | None = None) -> Extraction:
    """A cached result for a new job: new IDs, the caller's document ID, a note saying so."""
    return cached.model_copy(update={
        "id": result_id,
        "job_id": job_id,
        "document_id": document_id,
        "source_url": source_url,
        "fields": {k: _rebind(v, document_id) for k, v in cached.fields.items()},
        "lines": [ln.model_copy(update={"amount": _rebind(ln.amount, document_id)})
                  for ln in cached.lines],
        "total": _rebind(cached.total, document_id),
        "notes": [*cached.notes,
                  f"cache: reused result {cached.id} from {cached.created_at.isoformat()} "
                  "(same file and request)"],
        "created_at": created_at,
    })
