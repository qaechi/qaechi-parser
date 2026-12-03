# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Job and result storage.

The default store keeps everything in memory, which is enough for one process.
Set QAECHI_DATABASE_URL to share jobs and results across processes and hosts (PostgreSQL, MySQL
or MongoDB; needed for queue mode with workers). Or plug in your own backend with `set_store()`; it only
has to match `Store`.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Literal, Protocol

from . import config
from .schemas import Extraction, Job, JobRequest, JobStatus


def now() -> datetime:
    return datetime.now(timezone.utc)


class Store(Protocol):
    def insert_job(self, job_id: str, req: JobRequest) -> Job: ...

    def get_job(self, job_id: str) -> Job | None: ...

    def update_job(self, job_id: str, status: JobStatus, *, error: str | None = None,
                   error_code: str | None = None, result_id: str | None = None) -> None: ...

    def save_result(self, result: Extraction) -> str: ...

    def get_result(self, result_id: str) -> Extraction | None: ...

    def list_results(self, *, document_id: str | None, limit: int,
                     offset: int) -> tuple[list[Extraction], int]: ...


# What a worker should do with a delivered job. Optional for custom stores; without `claim`
# the worker falls back to checking the status, which cannot cap redeliveries.
Claim = Literal["run", "done", "gave_up"]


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
                   error_code: str | None = None, result_id: str | None = None) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            done = status in ("succeeded", "failed")
            self._jobs[job_id] = job.model_copy(update={
                "status": status,
                "error": error,
                "error_code": error_code,
                "result_id": result_id or job.result_id,
                "finished_at": now() if done else None,
            })

    def claim(self, job_id: str, max_attempts: int) -> Claim:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status in ("succeeded", "failed"):
                return "done"
            if job.attempts >= max_attempts:
                self._jobs[job_id] = job.model_copy(update={
                    "status": "failed", "finished_at": now(),
                    "error": f"gave up after {job.attempts} attempts",
                    "error_code": "max_attempts"})
                return "gave_up"
            self._jobs[job_id] = job.model_copy(update={"status": "running",
                                                        "attempts": job.attempts + 1})
            return "run"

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


_store: Store | None = None
_store_lock = threading.Lock()


def open_store(url: str, *, pool_size: int = 5) -> Store:
    """Pick the backend from the URL scheme.

    postgresql://  PostgreSQL, Supabase, Neon, Amazon Aurora PostgreSQL, ...   [postgres] extra
    mysql://       MySQL, MariaDB, Amazon Aurora MySQL, ...                     [mysql] extra
    mongodb://     MongoDB, MongoDB Atlas (mongodb+srv://), Amazon DocumentDB   [mongodb] extra
    """
    scheme = url.split("://", 1)[0].lower()
    if scheme in ("postgres", "postgresql"):
        from .pgstore import PostgresStore

        return PostgresStore(url, pool_size=pool_size)
    if scheme in ("mysql", "mariadb", "mysql+pymysql"):
        from .mysqlstore import MySQLStore

        return MySQLStore(url, pool_size=pool_size)
    if scheme in ("mongodb", "mongodb+srv"):
        from .mongostore import MongoStore

        return MongoStore(url, pool_size=pool_size)
    raise ValueError(f"QAECHI_DATABASE_URL: unsupported scheme {scheme}:// "
                     "(use postgresql://, mysql:// or mongodb://)")


def _default() -> Store:
    url = config.database_url()
    if url:
        return open_store(url, pool_size=config.database_pool_size())
    return MemoryStore()


def get_store() -> Store:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = _default()
    return _store


def set_store(store: Store | None) -> None:
    """Replace the store. None goes back to the default chosen from the environment."""
    global _store
    _store = store


def backend_name() -> str:
    current = get_store()
    if isinstance(current, MemoryStore):
        return "memory"
    return getattr(current, "backend", type(current).__name__)
