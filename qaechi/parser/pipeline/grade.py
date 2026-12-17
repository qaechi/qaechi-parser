# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Groundedness grader. A secondary signal only.

The grader is also an LLM, so its errors correlate with the extractor's. Base hard
decisions on deterministic checks (quote_check, arithmetic) on the caller side.
No key means 'unknown', never an optimistic 'yes'.

QAECHI_GRADE_PROVIDER and QAECHI_GRADE_MODEL send the grade to another model than the
extraction, for example a stronger paid one that reads the short claim list on its own.
"""

from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel, Field

from .. import config, llm
from ..registry import ParseOutput
from ..schemas import FieldValue, Groundedness
from .chunk import Chunk
from .masking import Masking
from .prompts import GRADE_SYSTEM_PROMPT, fence

log = logging.getLogger(__name__)


class Verdict(BaseModel):
    # Two values, not free text: a format-constrained small model otherwise writes "." or ":"
    # here, which reads as "no" and sends the document through extraction again.
    binary_score: Literal["yes", "no"] = Field(description="'yes' if supported, otherwise 'no'")


def _claim(name: str, value: FieldValue) -> str:
    quote = value.provenance.quote if value.provenance else ""
    return f"- {name}: {value.value} (quote: {quote})"


def claims(out: ParseOutput) -> list[str]:
    rows = [_claim(k, v) for k, v in out.fields.items() if v.value is not None]
    rows += [_claim(ln.label, ln.amount) for ln in out.lines]
    if out.total is not None and out.total.value is not None:
        rows.append(_claim("total", out.total))
    return rows


def grade(out: ParseOutput, chunks: list[Chunk], masking: Masking | None = None) -> Groundedness:
    rows = claims(out)
    if not rows or not chunks or not config.llm_available("grade"):
        return "unknown"
    context = "\n\n".join(c.content for c in chunks)
    values = "\n".join(rows)
    if masking:
        context, values = masking.for_grading(context), masking.for_grading(values)
    try:
        llm.check_input_chars(context, "grade")
        verdict = llm.structured(
            Verdict, GRADE_SYSTEM_PROMPT,
            f"Source:\n{fence(context)}\n\nValues:\n{values}", role="grade")
    except Exception:  # noqa: BLE001 - a failed grade must not fail the job
        log.exception("grade failed, leaving it unknown")
        return "unknown"
    return "yes" if verdict.binary_score.strip().lower() == "yes" else "no"
