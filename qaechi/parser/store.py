"""Job and result storage.

The default store keeps everything in memory, which is enough for one process.
Plug in your own backend with `set_store()`; it only has to match `Store`.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Protocol

from . import config
from .schemas import Extraction, Job, JobRequest, JobStatus


def now() -> datetime:
    return datetime.now(timezone.utc)


class Store(Protocol):
    def insert_job(self, job_id: str, req: JobRequest) -> Job: ...

    def get_job(self, job_id: str) -> Job | None: ...

    def update_job(self, job_id: str, status: JobStatus, *, error: str | None = None,
                   result_id: str | None = None) -> None: ...

    def save_result(self, result: Extraction) -> str: ...

    def get_result(self, result_id: str) -> Extraction | None: ...

    def list_results(self, *, document_id: str | None, limit: int,
                     offset: int) -> tuple[list[Extraction], int]: ...


class MemoryStore:
    def __init__(self, max_results: int | None = None) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._results: OrderedDict[str, Extraction] = OrderedDict()
        self._max_results = max_results or config.memory_max_results()

    def insert_job(self, job_id: str, req: JobRequest) -> Job:
        job = Job(job_id=job_id, status="queued", document_id=req.document_id,
                  doc_type=req.doc_type, created_at=now())
        with self._lock:
            self._jobs[job_id] = job
        return job

    def get_job(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update_job(self, job_id: str, status: JobStatus, *, error: str | None = None,
                   result_id: str | None = None) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            done = status in ("succeeded", "failed")
            self._jobs[job_id] = job.model_copy(update={
                "status": status,
                "error": error,
                "result_id": result_id or job.result_id,
                "finished_at": now() if done else None,
            })

    def save_result(self, result: Extraction) -> str:
        with self._lock:
            self._results[result.id] = result
            # Drop the oldest results so memory stays bounded.
            while len(self._results) > self._max_results:
                self._results.popitem(last=False)
        return result.id

    def get_result(self, result_id: str) -> Extraction | None:
        with self._lock:
            return self._results.get(result_id)

    def list_results(self, *, document_id: str | None, limit: int,
                     offset: int) -> tuple[list[Extraction], int]:
        with self._lock:
            items = [r for r in reversed(self._results.values())
                     if document_id is None or r.document_id == document_id]
        return items[offset:offset + limit], len(items)


_store: Store = MemoryStore()


def get_store() -> Store:
    return _store


def set_store(store: Store) -> None:
    global _store
    _store = store


def backend_name() -> str:
    return "memory" if isinstance(_store, MemoryStore) else type(_store).__name__
