# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Pipeline nodes and branches. LangGraph and the sequential runner use the same functions.

There is no gate node. Accepting or rejecting a result is the caller's job:
whoever extracts a value should not also be the one who approves it.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Literal

from .. import cache, config, registry, sources, telemetry
from ..providers import embeddings
from ..schemas import Extraction, QuoteCheck, SecurityReport
from ..store import get_store, now
from . import extract as ex
from . import hidden, instructions, masking, output_mask
from . import index as vector
from .chunk import chunk_pages
from .grade import grade
from .load import empty_pages, load, loader_meta
from .ocr import OcrSettings, number_notes
from .prompts import PROMPT_VERSION
from .retrieve import MAX_REWRITES, can_broaden, narrow, queries
from .state import PipelineState
from .verbatim import check_quotes, value_in_quote

log = logging.getLogger("qaechi.parser.pipeline")


def fetch(state: PipelineState) -> dict[str, Any]:
    req = state["req"]
    output_mask.check_request(req.fields)
    path = state.get("local_path")
    if path is None:
        fetched = sources.fetch(req.source)
        if fetched is not None:
            path = fetched.path
            if fetched.temporary:
                state["run"]["temp_path"] = path

    spec = registry.find(req.doc_type, path, req.source_kind)
    if spec is not None:
        return {"path": path, "route": "parser", "parser": spec, **_cached(path, req, spec)}
    if path is None:
        return {"path": None, "route": "stub", "parser": None,
                "stub_reason": "no source backend configured"}
    if not config.llm_available():
        return {"path": path, "route": "stub", "parser": None,
                "stub_reason": f"no parser for doc_type '{req.doc_type}' and no LLM configured"}
    return {"path": path, "route": "llm", "parser": None, **_cached(path, req, None)}


def _cached(path: str | None, req: Any, spec: Any) -> dict[str, Any]:
    """Look the request up in the result cache (QAECHI_CACHE). Empty when off or no file."""
    store = cache.get_cache()
    if store is None or path is None:
        return {}
    key = cache.key_for(path, req, spec)
    found = cache.lookup(store, key)
    if found is None:
        return {"cache_key": key}
    log.info("cache hit for doc=%s, reusing result %s", req.document_id, found.id)
    return {"cache_key": key, "cached": found, "route": found.route}


def after_fetch(state: PipelineState) -> Literal["parse", "load", "extract", "save"]:
    if state.get("cached") is not None:
        return "save"
    route = state["route"]
    if route == "parser":
        return "parse"
    return "load" if route == "llm" else "extract"


def parse(state: PipelineState) -> dict[str, Any]:
    req = state["req"]
    spec = state["parser"]
    assert spec is not None and state.get("path")
    doc = registry.ParseInput(path=state["path"], document_id=req.document_id,
                              doc_type=req.doc_type, period=req.period,
                              source_kind=req.source_kind, fields=tuple(req.fields),
                              source_url=req.source_url)
    t0 = time.monotonic()
    out = ex.run_parser(spec, doc)
    log.info("parser %s done in %.1fs, %d fields, %d lines", spec.name,
             time.monotonic() - t0, len(out.fields), len(out.lines))
    # Values read straight from cells are not generated, so they are not graded.
    return {"output": out, "verdict": "yes", "context": []}


def load_pages(state: PipelineState) -> dict[str, Any]:
    return {"pages": load(state["path"] or "", config.pdf_password(), config.pdf_engine(),
                          config.html_main(), OcrSettings.from_config(), config.hidden_text())}


def chunk(state: PipelineState) -> dict[str, Any]:
    req = state["req"]
    chunks = chunk_pages(state["pages"], req.doc_type, req.period)
    calls: tuple[masking.Destination, ...] = ("extract", "grade", "embed")
    if any(masking.needed(call) for call in calls):
        table = masking.Masking()
        table.learn(chunks)
        return {"chunks": chunks, "masking": table}
    return {"chunks": chunks}


def _masking(state: PipelineState, call: masking.Destination) -> masking.Masking | None:
    """The job's table when this call leaves without ID numbers, else None."""
    return state["masking"] if masking.needed(call) else None


def index(state: PipelineState) -> dict[str, Any]:
    # Indexing only helps narrowing. Its failure must not fail extraction.
    if not config.retrieve_enabled():
        return {}
    reason = embeddings.blocked_reason()
    if reason:
        log.warning("QAECHI_RETRIEVE is on, but %s; sending every chunk instead", reason)
        return {}
    try:
        table = _masking(state, "embed")
        chunks = table.chunks(state["chunks"]) if table else state["chunks"]
        stored = vector.index.store(state["req"].document_id, chunks)
        log.info("indexed %d chunks", stored)
    except Exception:  # noqa: BLE001
        log.warning("indexing failed, extraction continues", exc_info=True)
    return {}


def retrieve(state: PipelineState) -> dict[str, Any]:
    chunks = state["chunks"]
    if not config.retrieve_enabled():
        return {"context": chunks, "retrieval": None}
    req = state["req"]
    context, info = narrow(req.document_id, chunks, queries(req.fields, req.lines))
    return {"context": context, "retrieval": info}


def extract(state: PipelineState) -> dict[str, Any]:
    req = state["req"]
    if state["route"] == "stub":
        return {"output": ex.run_stub(req.fields, state.get("stub_reason", "no input")),
                "context": []}
    context = state.get("context", [])
    t0 = time.monotonic()
    out = ex.run_llm(req.document_id, req.fields, req.lines, context, _masking(state, "extract"))
    log.info("llm extraction done in %.1fs over %d chunks", time.monotonic() - t0, len(context))
    return {"output": out}


def grade_node(state: PipelineState) -> dict[str, Any]:
    if state["route"] == "stub":
        return {"verdict": "unknown"}
    return {"verdict": grade(state["output"], state.get("context", []),
                             _masking(state, "grade"))}


def after_grade(state: PipelineState) -> Literal["rewrite", "save"]:
    # Retry only on a clear 'no', only once, and only if there is more context to add.
    if (
        config.rewrite_enabled()
        and state.get("verdict") == "no"
        and state.get("attempts", 0) < MAX_REWRITES
        and can_broaden(state.get("chunks", []), state.get("context", []))
    ):
        return "rewrite"
    return "save"


def rewrite(state: PipelineState) -> dict[str, Any]:
    log.info("grade said no, extracting again with the full context")
    return {"context": state["chunks"], "attempts": state.get("attempts", 0) + 1}


def save(state: PipelineState) -> dict[str, Any]:
    req = state["req"]
    hit = state.get("cached")
    if hit is not None:
        return _finish(state, cache.reuse(hit, result_id=str(uuid.uuid4()),
                                          job_id=state.get("job_id"),
                                          document_id=req.document_id, created_at=now(),
                                          source_url=req.source_url))
    out = state["output"]
    spec = state.get("parser")
    route = state["route"]
    payload = dict(out.payload)
    if state.get("retrieval") is not None:
        payload["retrieval"] = {**(state["retrieval"] or {}), "attempts": state.get("attempts", 0)}

    if route == "parser" and spec is not None:
        version = f"{spec.name}-{spec.version}"
    elif route == "llm":
        version = f"llm-{config.llm_model()}-p{PROMPT_VERSION}"
    else:
        version = None

    notes = list(out.notes)
    empty = empty_pages(state.get("pages", []))
    if route == "llm" and empty:
        # Say which pages had nothing to read, so a scanned page is not a silent gap.
        shown = ", ".join(map(str, empty[:20])) + (" ..." if len(empty) > 20 else "")
        hint = ("OCR found no text or did not reach them" if config.ocr_engine() != "off"
                else "scanned? add OCR in front")
        notes.append(f"no text on {len(empty)} page(s): {shown} ({hint})")
    found = loader_meta(state.get("pages", [])) if route == "llm" else {}
    notes.extend(found.get("notes", []))
    if found.get("structuredData"):
        payload["structuredData"] = found["structuredData"]
    if found.get("ocr"):
        payload["ocr"] = found["ocr"]
    hidden_found = hidden.findings(found)
    hidden_note = hidden.note(hidden_found, config.hidden_text())
    if hidden_note:
        notes.append(hidden_note)
    instruction_pages = (instructions.pages_with_instructions(state.get("pages", []))
                         if route == "llm" and config.instruction_check() else {})
    if hidden_found or instruction_pages:
        telemetry.record_security(hidden_found, instruction_pages)

    table = state.get("masking")
    covered = table.counts() if table else {}
    masked_note = masking.note(covered)
    if masked_note:
        notes.append(masked_note)
        telemetry.record_masked(covered)

    groundedness = state.get("verdict", "unknown")
    read_by_ocr = [(name, fv) for name, fv in _cited(out) if fv.provenance and fv.provenance.ocr]
    for name, fv in read_by_ocr:
        notes.extend(number_notes(name, fv.provenance.quote if fv.provenance else None))
    if read_by_ocr and groundedness == "yes":
        # The grader saw the OCR text, not the paper: its 'yes' cannot vouch for these values.
        groundedness = "unknown"
        notes.append(f"groundedness: 'yes' lowered to 'unknown' because {len(read_by_ocr)} "
                     "value(s) were read by OCR")
    instruction_note = instructions.note(instruction_pages)
    if instruction_note:
        notes.append(instruction_note)
        if groundedness == "yes":
            # The grader read text that tries to steer it; its 'yes' is not evidence.
            groundedness = "unknown"
            notes.append("groundedness: 'yes' lowered to 'unknown' because the document has "
                         "instruction-like text")
    if route == "llm":
        doubtful = _doubtful(out, req.fields)
        notes.extend(doubtful)
        if doubtful and groundedness == "yes":
            # The grader read the source, not each value against its quote.
            groundedness = "unknown"
            notes.append(f"groundedness: 'yes' lowered to 'unknown' because {len(doubtful)} "
                         "value(s) have no quote or are not what their quote says")

    result = Extraction(
        id=str(uuid.uuid4()),
        job_id=state.get("job_id"),
        document_id=req.document_id,
        doc_type=req.doc_type,
        route=route,
        parser=spec.name if spec else None,
        parser_version=version,
        fields=out.fields,
        lines=out.lines,
        total=out.total,
        groundedness=groundedness,
        quote_check=check_quotes(out.fields, out.lines, out.total, state.get("context", []))
        if route == "llm" else QuoteCheck(),
        stub=route == "stub",
        notes=notes,
        payload=payload,
        created_at=now(),
        source_url=req.source_url,
    )
    covered_out = output_mask.apply(result, req.fields)
    if covered_out:
        result.notes.append(output_mask.note(covered_out) or "")
        telemetry.record_masked(covered_out, "output")
    if route == "llm" or covered_out:
        result.security = SecurityReport(
            hidden_text_pages=sorted({h.page for h in hidden_found if h.page is not None}),
            instruction_pages=sorted(instruction_pages),
            masked_for_model=covered, masked_in_output=covered_out)
    key = state.get("cache_key")
    active = cache.get_cache() if key else None
    if active is not None and key:
        cache.store(active, key, result)
    return _finish(state, result)


def _cited(out: Any) -> list[tuple[str, Any]]:
    """(name, FieldValue) for every value, named as in quote_check and notes."""
    cited = [(f"fields.{k}", v) for k, v in out.fields.items()]
    cited += [(f"lines[{i}].amount", ln.amount) for i, ln in enumerate(out.lines)]
    if out.total is not None:
        cited.append(("total", out.total))
    return cited


def _doubtful(out: Any, specs: list[Any]) -> list[str]:
    """Notes for values the quote check cannot vouch for. Values are never changed.

    - a value without a quote: there is nothing to check it against
    - a value its own quote does not show, such as 1234567892 quoted from 123-45-67892, or a
      registration number quoted from the company's name: the quote is real, so the quote
      check passes, but the value was not read from it
    """
    kinds = {f"fields.{f.name}": f.kind for f in specs}
    notes: list[str] = []
    for name, fv in _cited(out):
        if fv.value is None:
            continue
        if fv.provenance is None:
            notes.append(f"{name}: no quote; the value cannot be checked against the source")
            continue
        # Line amounts and the total are numbers.
        kind = kinds.get(name, "text" if name.startswith("fields.") else "number")
        if value_in_quote(fv.value, fv.provenance.quote, kind) is False:
            notes.append(f"{name}: {fv.value!r} is not what its quote "
                         f"{fv.provenance.quote!r} says")
    return notes


def _finish(state: PipelineState, result: Extraction) -> dict[str, Any]:
    job_id = state.get("job_id")
    if job_id is not None:
        get_store().save_result(result)
        get_store().update_job(job_id, "succeeded", result_id=result.id)
    return {"result": result}
