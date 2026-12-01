# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Does each quote actually appear in the source?

A model can invent a line and a matching quote, and a number-in-quote check passes
both. Only this service holds the source text, so it checks here and reports the
fields it could not find. It does not reject anything; the caller decides.

What is normalized before matching, and nothing else:

  - Unicode compatibility forms (NFKC): full-width `１,０００` = `1,000`, NBSP = space
  - typographic quotes and dashes: `“ ” ‘ ’` = `" '`, `‐ ‑ ‒ – −` = `-`
  - markdown that loaders add: table pipes, `**bold**` / `__bold__` markers, `<br>`
  - runs of whitespace

Letters, digits, punctuation and their order are compared as they are, so a changed
digit, a moved decimal point or a dropped minus sign never matches.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from ..schemas import FieldValue, LineItem, QuoteCheck
from .chunk import Chunk

_SPACE = re.compile(r"\s+")
_PIPE = re.compile(r"\s*\|\s*")
_MARKUP = re.compile(r"\*\*|__|<br\s*/?>", re.I)
_TYPOGRAPHY = str.maketrans({
    "“": '"', "”": '"', "„": '"', "‘": "'", "’": "'",
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "−": "-",
})


@lru_cache(maxsize=4096)
def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_TYPOGRAPHY)
    text = _MARKUP.sub(" ", text)
    return _SPACE.sub(" ", _PIPE.sub(" ", text)).strip()


def find_chunk(quote: str | None, chunks: list[Chunk]) -> Chunk | None:
    if not quote or not quote.strip():
        return None
    needle = normalize(quote)
    if not needle:
        return None
    return next((c for c in chunks if needle in normalize(c.content)), None)


def check_quotes(fields: dict[str, FieldValue], lines: list[LineItem],
                 total: FieldValue | None, chunks: list[Chunk]) -> QuoteCheck:
    cited: list[tuple[str, FieldValue]] = [(f"fields.{k}", v) for k, v in fields.items()]
    cited += [(f"lines[{i}].amount", ln.amount) for i, ln in enumerate(lines)]
    if total is not None:
        cited.append(("total", total))

    check = QuoteCheck()
    for name, value in cited:
        # Values without provenance are the caller's "missing evidence" case, not ours.
        if value.provenance is None:
            continue
        check.checked += 1
        if find_chunk(value.provenance.quote, chunks) is None:
            check.not_in_source.append(name)
    return check
