# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""In-memory vector index, used to narrow long documents before extraction.

Search is always filtered by document_id. Mixing in another document's text is not
a worse answer, it is a wrong one.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass

from .. import config, llm
from .chunk import Chunk


@dataclass
class Hit:
    ord: int
    score: float


class MemoryIndex:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._docs: dict[str, list[tuple[int, list[float]]]] = {}

    def store(self, document_id: str, chunks: list[Chunk]) -> int:
        if not chunks:
            return 0
        llm.check_embed_count(len(chunks))
        vectors = llm.embed_documents([c.content for c in chunks])
        with self._lock:
            # Re-indexing a document replaces its old chunks.
            self._docs[document_id] = [(c.ord, v) for c, v in zip(chunks, vectors)]
        return len(chunks)

    def search(self, document_id: str, query: str, top_k: int) -> list[Hit]:
        with self._lock:
            rows = list(self._docs.get(document_id, []))
        if not rows:
            return []
        q = llm.embed_query(query)
        floor = config.search_min_score()
        hits = [Hit(ord, _cosine(q, v)) for ord, v in rows]
        hits = [h for h in hits if h.score >= floor]
        return sorted(hits, key=lambda h: h.score, reverse=True)[:top_k]

    def has(self, document_id: str) -> bool:
        with self._lock:
            return bool(self._docs.get(document_id))


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


index = MemoryIndex()


def available() -> bool:
    # Embeddings go to the OpenAI-compatible endpoint only. With a local chat model, sending
    # every chunk there would take the documents out of the network, so retrieval stays off.
    return config.llm_provider() == "openai" and config.llm_available()
