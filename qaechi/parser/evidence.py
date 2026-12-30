# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""The checks behind a result, for programs that look at results afterwards (qaechi-eval).

A stored result holds quotes, not the document. These functions read the document again with
the same settings as extraction, repeat the checks, and ask the configured model. The modules
under `pipeline` can change in any release; the names here follow the version rules.
"""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from . import config, llm
from .pipeline import masking
from .pipeline.chunk import Chunk
from .pipeline.load import Page, load
from .pipeline.ocr import OcrSettings
from .pipeline.prompts import fence
from .pipeline.verbatim import find_chunk, value_in_quote

__all__ = ["Page", "ask_model", "fence", "quote_in_source", "read_pages", "value_in_quote"]

T = TypeVar("T", bound=BaseModel)


def read_pages(path: str) -> list[Page]:
    """The pages extraction would read: same PDF engine, OCR and hidden-text settings."""
    return load(path, config.pdf_password(), config.pdf_engine(), config.html_main(),
                OcrSettings.from_config(), config.hidden_text())


def quote_in_source(quote: str | None, pages: list[Page]) -> bool:
    """Is `quote` on one of the pages? Compared like `quoteCheck`, but against the document
    alone: the header line that extraction adds to each chunk is not part of it."""
    return find_chunk(quote, [Chunk(ord=i, page_no=p.page_no, content=p.text)
                              for i, p in enumerate(pages)]) is not None


def ask_model(schema: type[T], system: str, user: str) -> T:
    """One call to the grade model (QAECHI_GRADE_PROVIDER, QAECHI_GRADE_MODEL), answered as
    `schema`, with the rate limit, input limit and ID number masking of the pipeline.

    Masking is one way: numbers in the answer stay as marks. Wrap document text in `fence`."""
    if masking.needed("grade"):
        table = masking.Masking()
        table.learn([Chunk(ord=0, page_no=1, content=user)])
        user = table.for_grading(user)
    llm.check_input_chars(user, "model")
    return llm.structured(schema, system, user, role="grade")
