# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""MongoDB store: jobs and results shared by the API and every worker.

    pip install "qaechi-parser[mongodb]"
    QAECHI_DATABASE_URL=mongodb://qaechi:secret@db:27017/qaechi?authSource=admin

Works with MongoDB 7+, MongoDB Atlas (mongodb+srv://) and compatible services such as Amazon
DocumentDB. The database comes from the URL path (default `qaechi`). Collections: `qaechi_jobs`,
`qaechi_results`, and `qaechi_cache` for the result cache (a TTL index removes expired entries).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .schemas import Extraction, Job, JobRequest, JobStatus
from .store import Claim


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


class MongoStore:
    backend = "mongodb"

    def __init__(self, url: str, *, pool_size: int = 5) -> None:
        try:
            from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument
        except ImportError as exc:
            raise RuntimeError("a mongodb:// QAECHI_DATABASE_URL needs the mongodb extra: "
                               "pip install 'qaechi-parser[mongodb]'") from exc
        self._after = ReturnDocument.AFTER
        self._client: Any = MongoClient(url, maxPoolSize=pool_size, tz_aware=True,
                                        appname="qaechi-parser")
        db = self._client.get_default_database(default="qaechi")
        self._jobs = db["qaechi_jobs"]
        self._results = db["qaechi_results"]
        self._results.create_index([("document_id", ASCENDING), ("created_at", DESCENDING)],
                                   name="qaechi_results_document_idx")
        self._results.create_index([("created_at", DESCENDING)], name="qaechi_results_created_idx")
        self._cache = db["qaechi_cache"]
        self._cache.create_index([("expires_at", ASCENDING)], name="qaechi_cache_expires_idx",
                                 expireAfterSeconds=0)

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _job(doc: dict[str, Any] | None) -> Job | None:
        if doc is None:
            return None
        return Job(job_id=doc["_id"], status=doc["status"], document_id=doc["document_id"],
                   doc_type=doc["doc_type"], created_at=_utc(doc["created_at"]),
                   finished_at=_utc(doc.get("finished_at")), error=doc.get("error"),
                   error_code=doc.get("error_code"),
                   result_id=doc.get("result_id"), attempts=doc.get("attempts", 0))

    def insert_job(self, job_id: str, req: JobRequest) -> Job:
        # Idempotent: a job published by another system may already exist.
        self._jobs.update_one(
            {"_id": job_id},
            {"$setOnInsert": {"status": "queued", "document_id": req.document_id,
                              "doc_type": req.doc_type, "attempts": 0,
                              "request": req.model_dump(mode="json", by_alias=True),
                              "created_at": _now()}},
            upsert=True)
        job = self.get_job(job_id)
        assert job is not None
        return job

    def get_job(self, job_id: str) -> Job | None:
        return self._job(self._jobs.find_one({"_id": job_id}))

    def update_job(self, job_id: str, status: JobStatus, *, error: str | None = None,
                   error_code: str | None = None, result_id: str | None = None) -> None:
        done = status in ("succeeded", "failed")
        update: dict[str, Any] = {"status": status, "error": error, "error_code": error_code,
                                  "finished_at": _now() if done else None}
        if result_id is not None:
            update["result_id"] = result_id
        self._jobs.update_one({"_id": job_id}, {"$set": update})

    def claim(self, job_id: str, max_attempts: int) -> Claim:
        claimed = self._jobs.find_one_and_update(
            {"_id": job_id, "status": {"$in": ["queued", "running"]},
             "attempts": {"$lt": max_attempts}},
            {"$set": {"status": "running"}, "$inc": {"attempts": 1}},
            return_document=self._after)
        if claimed is not None:
            return "run"
        current = self._jobs.find_one_and_update(
            {"_id": job_id, "status": {"$in": ["queued", "running"]}},
            {"$set": {"status": "failed", "finished_at": _now()}},
            return_document=self._after)
        if current is None:
            return "done"
        self._jobs.update_one({"_id": job_id}, {"$set": {
            "error": f"gave up after {current.get('attempts', 0)} attempts",
            "error_code": "max_attempts"}})
        return "gave_up"

    def save_result(self, result: Extraction) -> str:
        self._results.update_one(
            {"_id": result.id},
            {"$setOnInsert": {"job_id": result.job_id, "document_id": result.document_id,
                              "doc_type": result.doc_type, "created_at": result.created_at,
                              "body": result.model_dump(mode="json", by_alias=True)}},
            upsert=True)
        return result.id

    def get_result(self, result_id: str) -> Extraction | None:
        doc = self._results.find_one({"_id": result_id}, {"body": 1})
        return Extraction.model_validate(doc["body"]) if doc else None

    def cache_get(self, key: str) -> Extraction | None:
        # The TTL monitor runs about once a minute, so check the expiry here as well.
        doc = self._cache.find_one({"_id": key, "expires_at": {"$gt": _now()}}, {"body": 1})
        return Extraction.model_validate(doc["body"]) if doc else None

    def cache_put(self, key: str, result: Extraction, ttl_seconds: int) -> None:
        self._cache.replace_one(
            {"_id": key},
            {"expires_at": _now() + timedelta(seconds=ttl_seconds),
             "body": result.model_dump(mode="json", by_alias=True)},
            upsert=True)

    def list_results(self, *, document_id: str | None, limit: int,
                     offset: int) -> tuple[list[Extraction], int]:
        query = {"document_id": document_id} if document_id else {}
        total = self._results.count_documents(query)
        cursor = (self._results.find(query, {"body": 1})
                  .sort([("created_at", -1), ("_id", 1)]).skip(offset).limit(limit))
        return [Extraction.model_validate(d["body"]) for d in cursor], int(total)
