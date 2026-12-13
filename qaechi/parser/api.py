# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""HTTP API.

qaechi-parser does not know users. The caller authorizes them and calls this service
with a shared token. Two layers of defense:
  1. bind to 127.0.0.1 so browsers cannot reach it (the main one)
  2. X-Internal-Token, in case another process on the host tries
Do not rely on the token alone and bind to 0.0.0.0.
"""

from __future__ import annotations

import hmac
import importlib.util
import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query

from . import (
    __version__,
    cache,
    config,
    doctor,
    jobqueue,
    ratelimit,
    registry,
    sources,
    store,
    telemetry,
)
from .pipeline import graph, ocr, run_job
from .schemas import Extraction, ExtractionList, ExtractionSummary, Job, JobRequest, ParserInfo

log = logging.getLogger(__name__)

OPTIONAL_MODULES = ("httpx", "pdfplumber", "pymupdf", "pymupdf4llm", "openpyxl", "pptx",
                    "langchain_openai", "langgraph", "confluent_kafka", "psycopg", "redis",
                    "pytesseract", "pypdfium2")
MAX_LIMIT = 200


def verify_token(x_internal_token: str | None = Header(default=None)) -> None:
    try:
        expected = config.internal_token()
    except config.MissingConfig as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    # Constant-time compare so response timing does not leak the token.
    if x_internal_token is None or not hmac.compare_digest(x_internal_token.encode(),
                                                           expected.encode()):
        raise HTTPException(status_code=401, detail="unauthorized")


router = APIRouter()


@router.post("/jobs", status_code=202, response_model=Job)
def create_job(req: JobRequest, background: BackgroundTasks) -> Job:
    # Return right away. Parsing takes minutes and callers should not hold a connection.
    job_id = str(uuid.uuid4())
    db = store.get_store()
    job = db.insert_job(job_id, req)
    if config.queue_mode() != "kafka":
        background.add_task(run_job, job_id, req)
        return job
    # Queue mode: a worker picks it up. The job row exists first, so a fast worker finds it.
    with telemetry.span("qaechi.submit", **{"qaechi.job_id": job_id,
                                            "qaechi.document_id": req.document_id}):
        try:
            jobqueue.submit(job_id, req, telemetry.inject())
        except jobqueue.QueueError as exc:
            log.error("job %s not queued: %s", job_id, exc)
            db.update_job(job_id, "failed", error=f"not queued: {exc}"[:500], error_code="internal")
            raise HTTPException(status_code=503, detail="queue unavailable, try again") from exc
    return job


@router.get("/jobs/{job_id}", response_model=Job)
def get_job(job_id: str) -> Job:
    job = store.get_store().get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@router.get("/results", response_model=ExtractionList)
def list_results(document_id: str | None = Query(default=None, alias="documentId"),
                 limit: int = Query(default=50, ge=1, le=MAX_LIMIT),
                 offset: int = Query(default=0, ge=0)) -> ExtractionList:
    items, total = store.get_store().list_results(document_id=document_id, limit=limit,
                                                  offset=offset)
    return ExtractionList(
        items=[ExtractionSummary.model_validate(r.model_dump()) for r in items],
        total=total, limit=limit, offset=offset)


@router.get("/results/{result_id}", response_model=Extraction)
def get_result(result_id: str) -> Extraction:
    result = store.get_store().get_result(result_id)
    if result is None:
        raise HTTPException(status_code=404, detail="result not found")
    return result


@router.get("/parsers", response_model=list[ParserInfo])
def list_parsers() -> list[ParserInfo]:
    return [p.info() for p in registry.parsers()]


def health() -> dict[str, object]:
    return {
        "status": "ok",
        "version": __version__,
        "stub_mode": sources.backend() is None,
        "source": sources.backend() or "none",
        "llm": config.llm_available(),
        # Names only. Server addresses stay out: /health needs no token.
        "llm_provider": config.llm_provider(),
        "llm_model": config.llm_model(),
        "grade_provider": config.llm_provider("grade"),
        "grade_model": config.llm_model("grade"),
        "store": store.backend_name(),
        "queue": config.queue_mode(),
        "cache": cache.backend_name(),
        "llm_rate_limit": ratelimit.backend_name(),
        "pipeline_engine": graph.engine(),
        "retrieve": config.retrieve_enabled(),
        "rewrite": config.rewrite_enabled(),
        "embedding_provider": config.embedding_provider(),
        "embedding_dim": config.embedding_dim(),
        # "off", or the engine and its version ("tesseract 5.5.0", "tesseract unavailable").
        "ocr": "off" if config.ocr_engine() == "off" else ocr.engine_label(),
        "parsers": [p.name for p in registry.parsers()],
        "optional_modules": {m: importlib.util.find_spec(m) is not None
                             for m in OPTIONAL_MODULES},
    }


def create_app() -> FastAPI:
    telemetry.setup()
    docs = config.api_docs_enabled()
    app = FastAPI(
        title="qaechi-parser",
        version=__version__,
        # Off by default: the schema lists every route without needing a token.
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.add_api_route("/health", health, methods=["GET"])
    app.include_router(router, dependencies=[Depends(verify_token)])
    registry.load_plugins()
    if config.queue_mode() == "kafka" and store.backend_name() == "memory":
        # Workers are other processes: they cannot see this process's memory.
        log.warning("QAECHI_QUEUE=kafka with the in-memory store: set QAECHI_DATABASE_URL so "
                    "workers and this API share job status")
    doctor.log_at_start()
    return app


app = create_app()
