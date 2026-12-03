# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""MySQL store: jobs and results shared by the API and every worker.

    pip install "qaechi-parser[mysql]"
    QAECHI_DATABASE_URL=mysql://qaechi:secret@db:3306/qaechi

Works with MySQL 8.4+, MariaDB 11+, Amazon Aurora MySQL and other MySQL-compatible services.
Tables are created on first use (`qaechi_jobs`, `qaechi_results`, `qaechi_cache`); results are
stored as JSON.
"""

from __future__ import annotations

import json
import queue
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .schemas import Extraction, Job, JobRequest, JobStatus
from .store import Claim

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS qaechi_jobs (
        job_id      VARCHAR(200) NOT NULL PRIMARY KEY,
        status      VARCHAR(16)  NOT NULL,
        document_id VARCHAR(200) NOT NULL,
        doc_type    VARCHAR(64)  NOT NULL,
        request     JSON         NOT NULL,
        attempts    INT          NOT NULL DEFAULT 0,
        error       TEXT,
        result_id   VARCHAR(64),
        created_at  DATETIME(6)  NOT NULL,
        finished_at DATETIME(6)
    ) CHARACTER SET utf8mb4""",
    """CREATE TABLE IF NOT EXISTS qaechi_results (
        id          VARCHAR(64)  NOT NULL PRIMARY KEY,
        job_id      VARCHAR(200),
        document_id VARCHAR(200) NOT NULL,
        doc_type    VARCHAR(64)  NOT NULL,
        created_at  DATETIME(6)  NOT NULL,
        body        JSON         NOT NULL,
        KEY qaechi_results_document_idx (document_id, created_at),
        KEY qaechi_results_created_idx (created_at)
    ) CHARACTER SET utf8mb4""",
    """CREATE TABLE IF NOT EXISTS qaechi_cache (
        cache_key   CHAR(64)     NOT NULL PRIMARY KEY,
        expires_at  DATETIME(6)  NOT NULL,
        body        JSON         NOT NULL,
        KEY qaechi_cache_expires_idx (expires_at)
    ) CHARACTER SET utf8mb4""",
)

JOB_COLUMNS = ("job_id, status, document_id, doc_type, created_at, finished_at, error, error_code, "
               "result_id, attempts")


def _utc(value: datetime | None) -> datetime | None:
    # MySQL DATETIME has no zone; everything is stored and read back as UTC.
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def _naive(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def connect_args(url: str) -> dict[str, Any]:
    """mysql://user:pass@host:3306/db?ssl=true -> PyMySQL connect() arguments."""
    parts = urlsplit(url)
    if parts.scheme not in ("mysql", "mariadb", "mysql+pymysql"):
        raise ValueError(f"not a MySQL URL: {parts.scheme}://")
    args: dict[str, Any] = {
        "host": parts.hostname or "localhost",
        "port": parts.port or 3306,
        "user": unquote(parts.username or ""),
        "password": unquote(parts.password or ""),
        "database": parts.path.lstrip("/") or None,
        "charset": "utf8mb4",
        "autocommit": True,
    }
    query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    if query.get("ssl", "").lower() in ("1", "true", "required", "require"):
        # Verify the server against the system CAs (managed services, PlanetScale, Aurora).
        args["ssl"] = {"ca": None}
        args["ssl_verify_cert"] = True
        args["ssl_verify_identity"] = True
    return args


class MySQLStore:
    backend = "mysql"

    def __init__(self, url: str, *, pool_size: int = 5) -> None:
        try:
            import pymysql
        except ImportError as exc:
            raise RuntimeError("a mysql:// QAECHI_DATABASE_URL needs the mysql extra: "
                               "pip install 'qaechi-parser[mysql]'") from exc
        self._pymysql = pymysql
        self._args = connect_args(url)
        self._pool: queue.LifoQueue[Any] = queue.LifoQueue(maxsize=pool_size)
        self._lock = threading.Lock()
        self._migrate()

    def _new(self) -> Any:
        return self._pymysql.connect(**self._args)

    @contextmanager
    def _conn(self) -> Iterator[Any]:
        try:
            conn = self._pool.get_nowait()
            conn.ping(reconnect=True)
        except queue.Empty:
            conn = self._new()
        try:
            yield conn
        except Exception:
            conn.close()
            raise
        else:
            try:
                self._pool.put_nowait(conn)
            except queue.Full:
                conn.close()

    def _run(self, sql: str, params: tuple[Any, ...] = ()) -> tuple[int, list[tuple[Any, ...]]]:
        with self._conn() as conn, conn.cursor() as cur:
            affected = cur.execute(sql, params)
            return affected, list(cur.fetchall() or [])

    def _migrate(self) -> None:
        # Several workers may start at once: serialize schema creation with a named lock.
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT GET_LOCK('qaechi_schema', 30)")
            try:
                for statement in SCHEMA:
                    cur.execute(statement)
                # 2.6: machine-readable failure code. MySQL has no ADD COLUMN IF NOT EXISTS.
                cur.execute("SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = "
                            "DATABASE() AND TABLE_NAME = 'qaechi_jobs' AND COLUMN_NAME = 'error_code'")
                row = cur.fetchone()
                if not row or not list(row.values() if isinstance(row, dict) else row)[0]:
                    cur.execute("ALTER TABLE qaechi_jobs ADD COLUMN error_code VARCHAR(64) NULL AFTER error")
            finally:
                cur.execute("SELECT RELEASE_LOCK('qaechi_schema')")

    def close(self) -> None:
        while True:
            try:
                self._pool.get_nowait().close()
            except queue.Empty:
                return

    def _job(self, job_id: str) -> Job | None:
        _, rows = self._run(f"SELECT {JOB_COLUMNS} FROM qaechi_jobs WHERE job_id = %s", (job_id,))
        if not rows:
            return None
        row = dict(zip(JOB_COLUMNS.split(", "), rows[0], strict=True))
        row["created_at"] = _utc(row["created_at"])
        row["finished_at"] = _utc(row["finished_at"])
        return Job.model_validate(row)

    def insert_job(self, job_id: str, req: JobRequest) -> Job:
        self._run(
            "INSERT IGNORE INTO qaechi_jobs (job_id, status, document_id, doc_type, request, "
            "created_at) VALUES (%s, 'queued', %s, %s, %s, UTC_TIMESTAMP(6))",
            (job_id, req.document_id, req.doc_type,
             json.dumps(req.model_dump(mode="json", by_alias=True), ensure_ascii=False)))
        job = self._job(job_id)
        assert job is not None
        return job

    def get_job(self, job_id: str) -> Job | None:
        return self._job(job_id)

    def update_job(self, job_id: str, status: JobStatus, *, error: str | None = None,
                   error_code: str | None = None, result_id: str | None = None) -> None:
        done = status in ("succeeded", "failed")
        self._run(
            "UPDATE qaechi_jobs SET status = %s, error = %s, error_code = %s, "
            "result_id = COALESCE(%s, result_id), "
            "finished_at = IF(%s, UTC_TIMESTAMP(6), NULL) WHERE job_id = %s",
            (status, error, error_code, result_id, done, job_id))

    def claim(self, job_id: str, max_attempts: int) -> Claim:
        affected, _ = self._run(
            "UPDATE qaechi_jobs SET status = 'running', attempts = attempts + 1 "
            "WHERE job_id = %s AND status IN ('queued', 'running') AND attempts < %s",
            (job_id, max_attempts))
        if affected:
            return "run"
        affected, _ = self._run(
            "UPDATE qaechi_jobs SET status = 'failed', finished_at = UTC_TIMESTAMP(6), "
            "error = CONCAT('gave up after ', attempts, ' attempts'), error_code = 'max_attempts' "
            "WHERE job_id = %s AND status IN ('queued', 'running')", (job_id,))
        return "gave_up" if affected else "done"

    def save_result(self, result: Extraction) -> str:
        self._run(
            "INSERT IGNORE INTO qaechi_results (id, job_id, document_id, doc_type, created_at, body) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (result.id, result.job_id, result.document_id, result.doc_type,
             _naive(result.created_at),
             json.dumps(result.model_dump(mode="json", by_alias=True), ensure_ascii=False)))
        return result.id

    def get_result(self, result_id: str) -> Extraction | None:
        _, rows = self._run("SELECT body FROM qaechi_results WHERE id = %s", (result_id,))
        return Extraction.model_validate_json(rows[0][0]) if rows else None

    def cache_get(self, key: str) -> Extraction | None:
        _, rows = self._run("SELECT body FROM qaechi_cache WHERE cache_key = %s "
                            "AND expires_at > UTC_TIMESTAMP(6)", (key,))
        return Extraction.model_validate_json(rows[0][0]) if rows else None

    def cache_put(self, key: str, result: Extraction, ttl_seconds: int) -> None:
        self._run(
            "INSERT INTO qaechi_cache (cache_key, expires_at, body) "
            "VALUES (%s, TIMESTAMPADD(SECOND, %s, UTC_TIMESTAMP(6)), %s) "
            "ON DUPLICATE KEY UPDATE expires_at = VALUES(expires_at), body = VALUES(body)",
            (key, ttl_seconds,
             json.dumps(result.model_dump(mode="json", by_alias=True), ensure_ascii=False)))
        # Expired rows are never read; drop a few on each write so the table stays small.
        self._run("DELETE FROM qaechi_cache WHERE expires_at <= UTC_TIMESTAMP(6) LIMIT 100")

    def list_results(self, *, document_id: str | None, limit: int,
                     offset: int) -> tuple[list[Extraction], int]:
        where, params = ("WHERE document_id = %s", (document_id,)) if document_id else ("", ())
        _, total = self._run(f"SELECT COUNT(*) FROM qaechi_results {where}", params)
        _, rows = self._run(
            f"SELECT body FROM qaechi_results {where} ORDER BY created_at DESC, id "
            "LIMIT %s OFFSET %s", (*params, limit, offset))
        return [Extraction.model_validate_json(r[0]) for r in rows], int(total[0][0])
