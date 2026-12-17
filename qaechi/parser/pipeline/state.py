# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Graph state. Nodes return partial updates that the graph merges.

`run` is shared with code outside the graph. If a node raises, the graph returns no
state, but the job wrapper still needs the temp file path to delete it.
"""

from __future__ import annotations

from typing import Any, TypedDict

from ..registry import ParseOutput, ParserSpec
from ..schemas import Extraction, Groundedness, JobRequest, Route
from .chunk import Chunk
from .load import Page
from .masking import Masking


class PipelineState(TypedDict, total=False):
    job_id: str | None
    req: JobRequest
    # Set for library calls that already have the file on disk.
    local_path: str | None
    started: float
    run: dict[str, Any]
    path: str | None
    route: Route
    parser: ParserSpec | None
    stub_reason: str
    pages: list[Page]
    chunks: list[Chunk]
    context: list[Chunk]
    retrieval: dict[str, Any] | None
    output: ParseOutput
    verdict: Groundedness
    attempts: int
    # QAECHI_MASK_FOR_MODEL: the job's placeholder table. Holds real ID numbers; never saved.
    masking: Masking
    result: Extraction
    # Result cache (QAECHI_CACHE): the key for this request and, on a hit, the stored result.
    cache_key: str
    cached: Extraction | None
