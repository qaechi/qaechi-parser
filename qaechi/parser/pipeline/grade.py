# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Groundedness grader. A secondary signal only.

The grader is also an LLM, so its errors correlate with the extractor's. Base hard
decisions on deterministic checks (quote_check, arithmetic) on the caller side.
No key means 'unknown', never an optimistic 'yes'.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from .. import config, llm
from ..registry import ParseOutput
from ..schemas import FieldValue, Groundedness
from .chunk import Chunk
from .prompts import GRADE_SYSTEM_PROMPT, fence

log = logging.getLogger(__name__)


class Verdict(BaseModel):
    binary_score: str = Field(description="'yes' if supported, otherwise 'no'")


def _claim(name: str, value: FieldValue) -> str:
    quote = value.provenance.quote if value.provenance else ""
    return f"- {name}: {value.value} (quote: {quote})"


def claims(out: ParseOutput) -> list[str]:
    rows = [_claim(k, v) for k, v in out.fields.items() if v.value is not None]
    rows += [_claim(ln.label, ln.amount) for ln in out.lines]
    if out.total is not None and out.total.value is not None:
        rows.append(_claim("total", out.total))
    return rows


def grade(out: ParseOutput, chunks: list[Chunk]) -> Groundedness:
    rows = claims(out)
    if not rows or not chunks or not config.llm_available():
        return "unknown"
    context = "\n\n".join(c.content for c in chunks)
    try:
        llm.check_input_chars(context, "grade")
        structured = llm.chat_model().with_structured_output(Verdict, method="function_calling")
        verdict: Verdict = llm.invoke_chat(structured, [
            {"role": "system", "content": GRADE_SYSTEM_PROMPT},
            {"role": "user", "content": f"Source:\n{fence(context)}\n\nValues:\n" + "\n".join(rows)},
        ])
    except Exception:  # noqa: BLE001 - a failed grade must not fail the job
        log.exception("grade failed, leaving it unknown")
        return "unknown"
    return "yes" if verdict.binary_score.strip().lower() == "yes" else "no"
