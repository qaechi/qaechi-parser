# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""PostgreSQL store: jobs and results shared by the API and every worker.

    pip install "qaechi-parser[postgres]"
    QAECHI_DATABASE_URL=postgresql://qaechi:secret@db:5432/qaechi

Any PostgreSQL 14+ works, including managed ones: Supabase (direct or pooler URL, add
?sslmode=require), Neon, Amazon RDS and Aurora PostgreSQL, Google Cloud SQL, Azure.

Tables are created on first use (`qaechi_jobs`, `qaechi_results`, and `qaechi_cache` for the
result cache). Results are kept as JSONB
so the wire format and the stored format stay the same.
"""

from __future__ import annotations

import logging
from typing import Any

from .schemas import Extraction, Job, JobRequest, JobStatus
from .store import Claim

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS qaechi_jobs (
    job_id      text PRIMARY KEY,
    status      text NOT NULL,
    document_id text NOT NULL,
    doc_type    text NOT NULL,
    request     jsonb NOT NULL,
    attempts    integer NOT NULL DEFAULT 0,
    error       text,
    result_id   text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE TABLE IF NOT EXISTS qaechi_results (
    id          text PRIMARY KEY,
    job_id      text,
    document_id text NOT NULL,
    doc_type    text NOT NULL,
    created_at  timestamptz NOT NULL,
    body        jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS qaechi_results_document_idx
    ON qaechi_results (document_id, created_at DESC);
CREATE INDEX IF NOT EXISTS qaechi_results_created_idx ON qaechi_results (created_at DESC);
CREATE TABLE IF NOT EXISTS qaechi_cache (
    key         text PRIMARY KEY,
    expires_at  timestamptz NOT NULL,
    body        jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS qaechi_cache_expires_idx ON qaechi_cache (expires_at);
-- 2.6: machine-readable failure code
ALTER TABLE qaechi_jobs ADD COLUMN IF NOT EXISTS error_code text;
"""

JOB_COLUMNS = ("job_id, status, document_id, doc_type, created_at, finished_at, error, error_code, "
               "result_id, attempts")


class PostgresStore:
    backend = "postgres"

    def __init__(self, url: str, *, pool_size: int = 5) -> None:
        try:
            from psycopg.types.json import Jsonb
            from psycopg_pool import ConnectionPool
        except ImportError as exc:
            raise RuntimeError("QAECHI_DATABASE_URL needs the postgres extra: "
                               "pip install 'qaechi-parser[postgres]'") from exc
        self._jsonb = Jsonb
        # prepare_threshold=None: no server-side prepared statements, so transaction-mode
        # poolers (Supabase pooler, PgBouncer, RDS Proxy) work as well as direct connections.
        self._pool = ConnectionPool(url, min_size=1, max_size=pool_size, open=True,
                                    kwargs={"autocommit": True, "prepare_threshold": None})
        self._migrate()

    def _migrate(self) -> None:
        # Several workers may start at once: serialize schema creation with an advisory lock.
        with self._pool.connection() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('qaechi_schema'))")
            conn.execute(SCHEMA)

    def close(self) -> None:
        self._pool.close()

    def _job(self, sql: str, params: tuple[Any, ...]) -> Job | None:
        with self._pool.connection() as conn:
            row = conn.execute(sql, params).fetchone()
        if row is None:
            return None
        keys = JOB_COLUMNS.split(", ")
        return Job.model_validate(dict(zip(keys, row, strict=True)))

    def insert_job(self, job_id: str, req: JobRequest) -> Job:
        # Idempotent: a job published by another system may already exist.
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO qaechi_jobs (job_id, status, document_id, doc_type, request) "
                "VALUES (%s, 'queued', %s, %s, %s) ON CONFLICT (job_id) DO NOTHING",
                (job_id, req.document_id, req.doc_type,
                 self._jsonb(req.model_dump(mode="json", by_alias=True))))
        job = self.get_job(job_id)
        assert job is not None
        return job

    def get_job(self, job_id: str) -> Job | None:
        return self._job(f"SELECT {JOB_COLUMNS} FROM qaechi_jobs WHERE job_id = %s", (job_id,))

    def update_job(self, job_id: str, status: JobStatus, *, error: str | None = None,
                   error_code: str | None = None, result_id: str | None = None) -> None:
        done = status in ("succeeded", "failed")
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE qaechi_jobs SET status = %s, error = %s, error_code = %s, "
                "result_id = COALESCE(%s, result_id), "
                "finished_at = CASE WHEN %s THEN now() ELSE NULL END WHERE job_id = %s",
                (status, error, error_code, result_id, done, job_id))

    def claim(self, job_id: str, max_attempts: int) -> Claim:
        with self._pool.connection() as conn:
            row = conn.execute(
                "UPDATE qaechi_jobs SET status = 'running', attempts = attempts + 1 "
                "WHERE job_id = %s AND status IN ('queued', 'running') AND attempts < %s "
                "RETURNING attempts", (job_id, max_attempts)).fetchone()
            if row is not None:
                return "run"
            row = conn.execute(
                "UPDATE qaechi_jobs SET status = 'failed', finished_at = now(), "
                "error = 'gave up after ' || attempts || ' attempts', error_code = 'max_attempts' "
                "WHERE job_id = %s AND status IN ('queued', 'running') RETURNING attempts",
                (job_id,)).fetchone()
        return "gave_up" if row is not None else "done"

    def save_result(self, result: Extraction) -> str:
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO qaechi_results (id, job_id, document_id, doc_type, created_at, body) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                (result.id, result.job_id, result.document_id, result.doc_type, result.created_at,
                 self._jsonb(result.model_dump(mode="json", by_alias=True))))
        return result.id

    def get_result(self, result_id: str) -> Extraction | None:
        with self._pool.connection() as conn:
            row = conn.execute("SELECT body FROM qaechi_results WHERE id = %s",
                               (result_id,)).fetchone()
        return Extraction.model_validate(row[0]) if row else None

    def cache_get(self, key: str) -> Extraction | None:
        with self._pool.connection() as conn:
            row = conn.execute("SELECT body FROM qaechi_cache WHERE key = %s AND expires_at > now()",
                               (key,)).fetchone()
        return Extraction.model_validate(row[0]) if row else None

    def cache_put(self, key: str, result: Extraction, ttl_seconds: int) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO qaechi_cache (key, expires_at, body) "
                "VALUES (%s, now() + %s * interval '1 second', %s) ON CONFLICT (key) DO UPDATE "
                "SET expires_at = EXCLUDED.expires_at, body = EXCLUDED.body",
                (key, ttl_seconds, self._jsonb(result.model_dump(mode="json", by_alias=True))))
            # Expired rows are never read; drop a few on each write so the table stays small.
            conn.execute("DELETE FROM qaechi_cache WHERE key IN (SELECT key FROM qaechi_cache "
                         "WHERE expires_at <= now() LIMIT 100)")

    def list_results(self, *, document_id: str | None, limit: int,
                     offset: int) -> tuple[list[Extraction], int]:
        where, params = ("WHERE document_id = %s", (document_id,)) if document_id else ("", ())
        with self._pool.connection() as conn:
            total = conn.execute(f"SELECT count(*) FROM qaechi_results {where}",
                                 params).fetchone()[0]
            rows = conn.execute(
                f"SELECT body FROM qaechi_results {where} "
                "ORDER BY created_at DESC, id LIMIT %s OFFSET %s",
                (*params, limit, offset)).fetchall()
        return [Extraction.model_validate(r[0]) for r in rows], int(total)
