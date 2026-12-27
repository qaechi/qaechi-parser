# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Extraction routes. All three produce the same `ParseOutput`.

  parser  a registered plugin reads the file directly. No tokens, confidence 1.0
  llm     structured output over the chunks, every value with a quote
  stub    nothing to read (no source or no LLM). Values stay null; nothing is invented
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, create_model

from .. import llm
from ..errors import InvalidRequest
from ..registry import ParseInput, ParseOutput, ParserSpec
from ..schemas import FieldKind, FieldSpec, FieldValue, LineItem, Provenance
from .chunk import Chunk
from .masking import PROMPT_RULE, Masking
from .prompts import EXTRACT_SYSTEM_PROMPT, QUOTE_RULE, fence
from .verbatim import find_chunk, iso_date

_TYPES: dict[FieldKind, type] = {"text": str, "integer": int, "number": float, "date": str}


class Cited(BaseModel):
    quote: str | None = Field(default=None, description="exact text copied from the document")
    page: int | None = Field(default=None, description="page number from the chunk header")
    confidence: float = Field(default=0.0, ge=0, le=1)


class CitedLine(Cited):
    label: str
    amount: float | None = None


def _field_model(spec: FieldSpec) -> type[Cited]:
    hint = "ISO date YYYY-MM-DD" if spec.kind == "date" else spec.kind
    return create_model(
        f"Field_{spec.name}",
        __base__=Cited,
        value=(_TYPES[spec.kind] | None, Field(default=None, description=hint)),
    )


def output_model(fields: list[FieldSpec], lines: bool) -> type[BaseModel]:
    """Build the structured-output schema from the requested fields."""
    defs: dict[str, Any] = {
        f.name: (_field_model(f) | None, Field(default=None, description=f.description or f.name))
        for f in fields
    }
    if lines:
        defs["lines"] = (list[CitedLine], Field(default_factory=list))
        defs["total"] = (CitedLine | None, Field(default=None, description="document total"))
    return create_model("Extracted", **defs)


def field_list(fields: list[FieldSpec], lines: bool) -> str:
    """The request in words, for a model that does not read the output schema."""
    rows = [f"- {f.name} ({f.kind})" + (f": {' '.join(f.description.split())}"
                                        if f.description.strip() else "") for f in fields]
    if lines:
        rows += ["- lines: every line item, with its label and amount",
                 "- total: the document total, with its label and amount"]
    return "Fields to extract:\n" + "\n".join(rows) + "\n\n" + QUOTE_RULE


def _number(value: float | None) -> int | float | None:
    # Keep integers as integers so amounts do not come back as 1000.0.
    if value is None:
        return None
    return int(value) if float(value).is_integer() else value


def cite(document_id: str, item: Cited | None, value: Any,
         chunks: list[Chunk]) -> FieldValue:
    if item is None:
        return FieldValue(value=None, confidence=0.0)
    prov = None
    if item.quote:
        chunk = find_chunk(item.quote, chunks)
        page = chunk.page_no if chunk else item.page
        # A quote not found is still marked when the page it claims was read by OCR.
        ocr = chunk.ocr if chunk else any(c.ocr and c.page_no == page for c in chunks)
        prov = Provenance(document_id=document_id, quote=item.quote,
                          chunk_id=chunk.ord if chunk else None, page=page,
                          locator=chunk.locator if chunk else None, ocr=ocr)
    return FieldValue(value=value, confidence=item.confidence, provenance=prov)


def run_llm(document_id: str, fields: list[FieldSpec], lines: bool,
            chunks: list[Chunk], masking: Masking | None = None) -> ParseOutput:
    """With `masking` the model reads placeholders; quotes are still checked against `chunks`."""
    if not fields and not lines:
        raise InvalidRequest("nothing to extract: pass `fields` or set `lines` to true")
    sent = masking.chunks(chunks) if masking else chunks
    context = "\n\n".join(c.content for c in sent)
    llm.check_input_chars(context, "extract")
    prompt = EXTRACT_SYSTEM_PROMPT + (PROMPT_RULE if masking else "")
    user = fence(context)
    if not getattr(llm.provider(), "shows_schema", True):
        # After the document: asked before it, a small model left every value empty.
        user += "\n\n" + field_list(fields, lines)
    data = llm.structured(output_model(fields, lines), prompt, user)
    notes = masking.restore(data, [f.name for f in fields], lines) if masking else []
    out = to_output(document_id, fields, lines, data, chunks)
    out.notes.extend(notes)
    return out


def to_output(document_id: str, fields: list[FieldSpec], lines: bool, data: BaseModel,
              chunks: list[Chunk]) -> ParseOutput:
    out = ParseOutput()
    for spec in fields:
        item = getattr(data, spec.name, None)
        raw = getattr(item, "value", None)
        value = _number(raw) if spec.kind in ("integer", "number") else raw
        if spec.kind == "date" and raw is not None:
            # Models copy the date as the document writes it. Only the form changes here;
            # a value that is not one clear date is kept as it is and noted.
            iso = iso_date(raw)
            value = iso or raw
            if iso is None:
                out.notes.append(f"fields.{spec.name}: {raw!r} is not a date in YYYY-MM-DD form")
        out.fields[spec.name] = cite(document_id, item, value, chunks)
    if lines:
        for ln in getattr(data, "lines", []):
            out.lines.append(LineItem(label=ln.label,
                                      amount=cite(document_id, ln, _number(ln.amount), chunks)))
        total = getattr(data, "total", None)
        out.total = cite(document_id, total, _number(getattr(total, "amount", None)), chunks)
    return out


def run_stub(fields: list[FieldSpec], reason: str) -> ParseOutput:
    return ParseOutput(
        fields={f.name: FieldValue() for f in fields},
        notes=[f"stub: {reason}"],
    )


def run_parser(spec: ParserSpec, doc: ParseInput) -> ParseOutput:
    return spec.fn(doc)
