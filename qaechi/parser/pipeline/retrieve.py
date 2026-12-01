# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Pick the chunks that hold evidence (QAECHI_RETRIEVE), and widen again on a failed grade
(QAECHI_REWRITE). Both are off by default because they change results.

- Short documents go in whole. Narrowing them only loses evidence.
- If search is unavailable or finds nothing, everything goes in. Never an empty context.
- Chunks keep document order. Score order would shuffle table rows.
- Rewrite widens to all chunks once. With temperature 0, same input means same answer,
  so there is no retry when the context is already complete.
"""

from __future__ import annotations

import logging
from typing import Any

from .. import config
from ..schemas import FieldSpec
from . import index as vector
from .chunk import Chunk

log = logging.getLogger(__name__)

TOP_K = 6
MAX_REWRITES = 1


def queries(fields: list[FieldSpec], lines: bool) -> list[str]:
    out = [f"{f.name}: {f.description}".strip(": ") for f in fields]
    if lines:
        out += ["line items with amounts", "total amount"]
    return out


def narrow(document_id: str, chunks: list[Chunk],
           asks: list[str]) -> tuple[list[Chunk], dict[str, Any]]:
    total_chars = sum(len(c.content) for c in chunks)
    if total_chars < config.retrieve_min_chars():
        return chunks, {"mode": "all", "reason": "short", "chunks": len(chunks)}
    if not vector.available() or not vector.index.has(document_id) or not asks:
        return chunks, {"mode": "all", "reason": "search_unavailable", "chunks": len(chunks)}

    by_ord = {c.ord: c for c in chunks}
    picked = {h.ord for q in asks for h in vector.index.search(document_id, q, TOP_K)
              if h.ord in by_ord}
    if not picked:
        return chunks, {"mode": "all", "reason": "no_hits", "chunks": len(chunks)}
    context = [by_ord[o] for o in sorted(picked)]
    log.info("narrowed doc=%s to %d/%d chunks", document_id, len(context), len(chunks))
    return context, {"mode": "retrieved", "chunks": len(context), "of": len(chunks)}


def can_broaden(chunks: list[Chunk], context: list[Chunk]) -> bool:
    return len(context) < len(chunks)
