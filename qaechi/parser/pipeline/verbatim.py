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

import datetime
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


# Numbers as documents write them: 1,820,000 or 1820000 or 0.5. A hyphen or a full stop
# between digit groups (123-45-67892, 2027.1.15) splits them into separate numbers.
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
# Amounts are often written in larger units: 3,300만원, 단위: 천원, 1.2억.
_SCALES = (1, 1_000, 10_000, 1_000_000, 100_000_000)
# An amount in Korean words (금 일억이천만원정): no digits, and no way to compare them here.
_WORDS = re.compile(r"[일이삼사오육칠팔구십백천만억]+\s*원")


def number_in_quote(value: object, quote: str | None) -> bool | None:
    """Is the numeric `value` written in `quote`?

    False also for a quote with no number in it at all, such as the label "부가세" quoted for
    a VAT amount. None only where this cannot be checked: no quote, or an amount in words."""
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not quote:
        return None
    numbers = [float(m.replace(",", "")) for m in _NUMBER.findall(normalize(quote))]
    if not numbers:
        return None if _WORDS.search(quote) else False
    return any(abs(n * scale - value) < 1e-6 * max(1.0, abs(value))
               for n in numbers for scale in _SCALES)


# Year, month and day in the orders documents write them: 2027-01-15, 2027. 1. 15.,
# 2027/01/15, 2027년 1월 15일. Anything after the day (a time, 까지) is not part of the date.
_DATE = re.compile(r"(\d{4})\s*(?:[-./]|년)\s*(\d{1,2})\s*(?:[-./]|월)\s*(\d{1,2})(?!\d)")


def iso_date(raw: object) -> str | None:
    """`raw` as YYYY-MM-DD when it holds exactly one real date, else None."""
    if not isinstance(raw, str):
        return None
    found = _DATE.findall(raw)
    if len(found) != 1:
        return None
    try:
        return datetime.date(*(int(x) for x in found[0])).isoformat()
    except ValueError:
        return None


_COMPANY = re.compile(r"\(주\)|㈜")


def _squash(text: str) -> str:
    return _SPACE.sub("", _COMPANY.sub("주식회사", normalize(text)))


def value_in_quote(value: object, quote: str | None, kind: str) -> bool | None:
    """Is `value` what its own quote says? None where that cannot be told from the quote.

    The quote check only asks whether the quote is in the source. A small model can quote the
    right line and still put something else in the value: the registration number as the
    company name, the label "합계" for the total. This compares the two:

      - integer, number: the number is written in the quote (number_in_quote)
      - date: the quote holds that one date, in any of the forms iso_date reads
      - text: the value appears in the quote, ignoring spaces and (주) = 주식회사
    """
    if value is None or not quote:
        return None
    if kind in ("integer", "number"):
        return number_in_quote(value, quote)
    if kind == "date":
        found = iso_date(quote)
        return None if found is None else found == value
    if isinstance(value, str):
        return _squash(value) in _squash(quote)
    return None
