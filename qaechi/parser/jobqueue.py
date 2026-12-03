# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Kafka messages for queue mode.

    pip install "qaechi-parser[kafka]"
    QAECHI_QUEUE=kafka QAECHI_KAFKA_BOOTSTRAP_SERVERS=kafka:9092

Topics (names configurable):
  qaechi.parse.jobs          job requests, key = documentId, consumed by `qaechi-parser worker`
  qaechi.parse.results       one event per finished job, key = documentId
  qaechi.parse.jobs.dlq      messages a worker could not read, with the reason in a header

Any system can publish a job, not only the HTTP API (for example a transactional outbox).
A job message:

  {"specVersion": "1", "jobId": "<uuid>", "request": {<JobRequest, camelCase>}}

plus an optional "runId" when the job belongs to a batch run; the result event carries it back.

Delivery is at least once. Workers commit after a job finishes and skip jobs that are
already done, so a redelivery does not parse the document twice.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from . import config
from .schemas import Job, JobRequest

log = logging.getLogger(__name__)

SPEC_VERSION = "1"
Headers = list[tuple[str, bytes]]


class QueueError(RuntimeError):
    pass


def encode_job(job_id: str, req: JobRequest, run_id: str | None = None) -> bytes:
    body: dict[str, Any] = {"specVersion": SPEC_VERSION, "jobId": job_id}
    if run_id is not None:
        body["runId"] = run_id
    body["request"] = req.model_dump(mode="json", by_alias=True)
    return json.dumps(body, ensure_ascii=False).encode()


@dataclass(frozen=True)
class JobMessage:
    job_id: str
    request: JobRequest
    # The batch run this job belongs to (contracts 1.1), returned in the result event.
    run_id: str | None = None


def decode_job(value: bytes | None) -> tuple[str, JobRequest]:
    """Raises ValueError with a short reason for anything a worker cannot run."""
    msg = decode_message(value)
    return msg.job_id, msg.request


def decode_message(value: bytes | None) -> JobMessage:
    """Like decode_job, with the envelope fields. Unknown top-level fields are ignored."""
    if not value:
        raise ValueError("empty message")
    try:
        body = json.loads(value)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"not JSON: {exc}") from exc
    if not isinstance(body, dict):
        raise ValueError("not a JSON object")
    if str(body.get("specVersion")) != SPEC_VERSION:
        raise ValueError(f"unsupported specVersion {body.get('specVersion')!r}")
    job_id = body.get("jobId")
    if not isinstance(job_id, str) or not 0 < len(job_id) <= 200:
        raise ValueError("jobId missing or invalid")
    run_id = body.get("runId")
    if run_id is not None and (not isinstance(run_id, str) or not 0 < len(run_id) <= 200):
        raise ValueError("runId invalid")
    try:
        req = JobRequest.model_validate(body.get("request"))
    except ValidationError as exc:
        raise ValueError(f"invalid request: {exc.error_count()} error(s)") from exc
    return JobMessage(job_id, req, run_id)


def encode_result(job: Job, route: str | None = None, groundedness: str | None = None,
                  run_id: str | None = None) -> bytes:
    def iso(value: datetime | None) -> str | None:
        return value.isoformat() if value else None

    return json.dumps({
        "specVersion": SPEC_VERSION,
        "jobId": job.job_id,
        "documentId": job.document_id,
        "docType": job.doc_type,
        "status": job.status,
        "resultId": job.result_id,
        "route": route,
        "groundedness": groundedness,
        "error": job.error,
        "errorCode": job.error_code,
        "runId": run_id,
        "attempts": job.attempts,
        "finishedAt": iso(job.finished_at),
    }, ensure_ascii=False).encode()


def headers_from(carrier: dict[str, str]) -> Headers:
    return [(k, v.encode()) for k, v in carrier.items()]


def carrier_from(headers: Headers | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in headers or []:
        if isinstance(value, bytes):
            try:
                out[key] = value.decode()
            except UnicodeDecodeError:
                continue
    return out


def client_conf() -> dict[str, Any]:
    servers = config.kafka_bootstrap_servers()
    if not servers:
        raise QueueError("QAECHI_KAFKA_BOOTSTRAP_SERVERS is not set")
    return {"bootstrap.servers": servers, **config.kafka_conf()}


_producer: Any = None
_producer_lock = threading.Lock()


def producer() -> Any:
    global _producer
    if _producer is None:
        with _producer_lock:
            if _producer is None:
                try:
                    from confluent_kafka import Producer
                except ImportError as exc:
                    raise QueueError("queue mode needs the kafka extra: "
                                     "pip install 'qaechi-parser[kafka]'") from exc
                # Idempotent producer with acks=all: no duplicates or reordering on retry.
                _producer = Producer({"acks": "all", "enable.idempotence": True,
                                      "compression.type": "zstd", **client_conf()})
    return _producer


def publish(topic: str, key: str, value: bytes, headers: Headers | None = None,
            timeout: float = 10.0) -> None:
    """Publish and wait for the broker to acknowledge. Raises QueueError on failure."""
    errors: list[Any] = []

    def delivered(err: Any, _msg: Any) -> None:
        if err is not None:
            errors.append(err)

    p = producer()
    try:
        p.produce(topic, value=value, key=key.encode(), headers=headers or [],
                  on_delivery=delivered)
    except BufferError as exc:
        raise QueueError(f"producer queue is full: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - KafkaException and friends
        raise QueueError(f"could not publish to {topic}: {exc}") from exc
    if p.flush(timeout) > 0:
        raise QueueError(f"no acknowledgement from Kafka within {timeout:.0f}s ({topic})")
    if errors:
        raise QueueError(f"Kafka rejected the message ({topic}): {errors[0]}")


def submit(job_id: str, req: JobRequest, carrier: dict[str, str] | None = None) -> None:
    publish(config.kafka_topic_jobs(), req.document_id, encode_job(job_id, req),
            headers_from(carrier or {}))
