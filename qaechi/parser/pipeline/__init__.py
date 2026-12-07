# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Run one job end to end: fetch, extract, grade, save.

Every failure ends as job status 'failed' with a short message. Stopping loudly beats
being quietly wrong. Results are proposals; nothing is final here.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from typing import Any

from .. import logs, telemetry
from ..errors import error_code
from ..schemas import Extraction, FieldSpec, JobRequest
from ..store import get_store
from . import graph

log = logging.getLogger(__name__)

__all__ = ["parse_file", "run_job"]


def _cleanup(run: dict[str, Any]) -> None:
    # Source documents can hold personal data. Do not leave copies behind.
    path = run.get("temp_path")
    if path and os.path.exists(path):
        try:
            os.unlink(path)
        except OSError:
            log.warning("could not delete temp file %s", path)


def run_job(job_id: str, req: JobRequest) -> Extraction | None:
    with logs.context(job_id=job_id, document_id=req.document_id):
        return _run_job(job_id, req)


def _run_job(job_id: str, req: JobRequest) -> Extraction | None:
    started = time.monotonic()
    store = get_store()
    store.update_job(job_id, "running")
    run: dict[str, Any] = {}
    log.info("job %s started doc=%s type=%s", job_id, req.document_id, req.doc_type)
    telemetry.setup()
    result: Extraction | None = None
    try:
        with telemetry.span("qaechi.job", **{"qaechi.job_id": job_id, "qaechi.doc_type": req.doc_type,
                                             "qaechi.document_id": req.document_id}):
            final = graph.run({"job_id": job_id, "req": req, "started": started,
                               "run": run, "attempts": 0})
        result = final.get("result")
        log.info("job %s finished in %.1fs", job_id, time.monotonic() - started)
        return result
    except Exception as exc:  # noqa: BLE001 - every failure becomes a job status
        log.exception("job %s failed", job_id)
        store.update_job(job_id, "failed", error=f"{type(exc).__name__}: {exc}"[:500],
                         error_code=error_code(exc))
        return None
    finally:
        _record(req, result, started)
        _cleanup(run)


def _record(req: JobRequest, result: Extraction | None, started: float) -> None:
    seconds = time.monotonic() - started
    if result is None:
        telemetry.record_job(None, req.doc_type, "failed", seconds)
        return
    telemetry.record_job(result.route, req.doc_type, "succeeded", seconds)
    telemetry.record_result(result)


def parse_file(path: str, doc_type: str, *, fields: list[FieldSpec | dict[str, Any]] | None = None,
               lines: bool = False, period: str | None = None, source_kind: str | None = None,
               document_id: str | None = None, source_url: str | None = None) -> Extraction:
    """Parse a local file in-process. Raises instead of recording a failed job."""
    specs = [f if isinstance(f, FieldSpec) else FieldSpec.model_validate(f) for f in fields or []]
    req = JobRequest(document_id=document_id or str(uuid.uuid4()), source=os.path.basename(path),
                     doc_type=doc_type, fields=specs, lines=lines, period=period,
                     source_kind=source_kind, source_url=source_url)
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    telemetry.setup()
    started = time.monotonic()
    result: Extraction | None = None
    try:
        with telemetry.span("qaechi.job", **{"qaechi.doc_type": doc_type,
                                             "qaechi.document_id": req.document_id}):
            final = graph.run({"job_id": None, "req": req, "local_path": os.path.abspath(path),
                               "started": started, "run": {}, "attempts": 0})
        result = final["result"]
        return result
    finally:
        _record(req, result, started)
