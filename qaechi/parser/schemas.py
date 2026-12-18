# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Wire contract. JSON is camelCase, Python stays snake_case."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def to_camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(word.capitalize() for word in rest)


class Base(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


FieldKind = Literal["text", "integer", "number", "date"]
Groundedness = Literal["yes", "no", "unknown"]
JobStatus = Literal["queued", "running", "succeeded", "failed"]
Route = Literal["parser", "llm", "stub"]
Value = str | int | float | None


class Provenance(Base):
    """Where a value came from. `quote` must be cut from the source as-is."""

    document_id: str
    chunk_id: int | None = None
    page: int | None = None
    quote: str
    # Position inside a document without fixed pages: HTML `#anchor` or CSS path.
    locator: str | None = Field(default=None, max_length=500)
    # The page was read by OCR: the quote matches the OCR text, which may differ from the
    # paper. Never graded `yes`; send the value for review. contracts 1.3.
    ocr: bool = False
    # ID numbers in the quote, or in the value of a sensitive field, were covered before the
    # result was stored. The quote check ran on the full quote. contracts 1.4.
    masked: bool = False


class FieldValue(Base):
    value: Value = None
    confidence: float = Field(default=0.0, ge=0, le=1)
    provenance: Provenance | None = None


class LineItem(Base):
    label: str
    amount: FieldValue


class FieldSpec(Base):
    """A field the caller wants. Used by the LLM route; parsers may ignore it."""

    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
    kind: FieldKind = "text"
    description: str = Field(default="", max_length=500)
    # The value itself is personal data: ID numbers in it are covered in the stored result,
    # as well as in its quote (output_mask.py). contracts 1.4.
    sensitive: bool = False


class QuoteCheck(Base):
    checked: int = 0
    not_in_source: list[str] = Field(default_factory=list)


class SecurityReport(Base):
    """What the security checks found: pages and counts only, never text. contracts 1.4."""

    hidden_text_pages: list[int] = Field(default_factory=list)
    instruction_pages: list[int] = Field(default_factory=list)
    masked_for_model: dict[str, int] = Field(default_factory=dict)
    masked_in_output: dict[str, int] = Field(default_factory=dict)


class Extraction(Base):
    """A proposal. Callers decide whether to accept it."""

    id: str
    job_id: str | None = None
    document_id: str
    doc_type: str
    route: Route
    parser: str | None = None
    parser_version: str | None = None
    fields: dict[str, FieldValue] = Field(default_factory=dict)
    lines: list[LineItem] = Field(default_factory=list)
    total: FieldValue | None = None
    groundedness: Groundedness = "unknown"
    quote_check: QuoteCheck = Field(default_factory=QuoteCheck)
    # True when nothing was read. Never treat stub values as real.
    stub: bool = False
    notes: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    # The request's sourceUrl, returned as is.
    source_url: str | None = Field(default=None, max_length=2000)
    # Present when the LLM route ran its checks, or when numbers were covered. contracts 1.4.
    security: SecurityReport | None = None


class ExtractionSummary(Base):
    id: str
    job_id: str | None = None
    document_id: str
    doc_type: str
    route: Route
    parser: str | None = None
    groundedness: Groundedness
    stub: bool
    created_at: datetime


class ExtractionList(Base):
    items: list[ExtractionSummary]
    total: int
    limit: int
    offset: int


class JobRequest(Base):
    document_id: str = Field(min_length=1, max_length=200)
    # Path relative to the configured source (local dir or HTTP base).
    source: str = Field(min_length=1, max_length=1000)
    doc_type: str = Field(min_length=1, max_length=64)
    fields: list[FieldSpec] = Field(default_factory=list, max_length=50)
    # Ask the LLM route for line items and a total as well.
    lines: bool = False
    period: str | None = Field(default=None, max_length=32)
    # Lets one doc_type pick between parsers, e.g. two vendors' invoices.
    source_kind: str | None = Field(default=None, max_length=64)
    # Audit only. qaechi-parser does not authorize users.
    requested_by: str | None = Field(default=None, max_length=200)
    # Where the source was published, for records and links. Never fetched.
    source_url: str | None = Field(default=None, max_length=2000)


class Job(Base):
    job_id: str
    status: JobStatus
    document_id: str
    doc_type: str
    created_at: datetime
    finished_at: datetime | None = None
    error: str | None = None
    # Machine-readable failure class (errors.py). Since 2.6.
    error_code: str | None = None
    result_id: str | None = None
    # Deliveries so far when a worker runs the job (queue mode). 0 for in-process jobs.
    attempts: int = 0


class ParserInfo(Base):
    name: str
    version: str
    doc_types: list[str]
    extensions: list[str]
    source_kinds: list[str]
