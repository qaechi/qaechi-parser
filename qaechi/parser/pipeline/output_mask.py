# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""ID numbers covered in the stored result (QAECHI_MASK_OUTPUT, FieldSpec.sensitive).

A quote is evidence for a reader, so a few leading digits are enough: `900101-1******`. The
value is what the caller asked for, so it is left as read, unless the field is marked
`sensitive`. Covering runs after the quote check, so `quoteCheck` still speaks for the full
quote, and before the cache and the store, so neither keeps the numbers.

Line labels, notes and the payload can repeat a quote or a value (a doubtful value is named with
its quote), so the numbers found in quotes and values are covered there too. A number found in a
`sensitive` field is covered in every quote, since another field can quote the same line.
"""

from __future__ import annotations

import importlib.util
from collections import Counter
from typing import Any

from .. import config
from ..schemas import Extraction, FieldSpec, FieldValue
from .masking import INSTALL, MaskingUnavailable


def setup_error() -> tuple[str, str] | None:
    """(what is wrong, what to do) when QAECHI_MASK_OUTPUT is set and cannot work."""
    kinds = config.mask_output()
    if not kinds:
        return None
    if importlib.util.find_spec("qaechi.security") is None:
        return "the security extra is not installed", INSTALL
    from qaechi.security import KINDS

    unknown = sorted(set(kinds) - set(KINDS))
    if unknown:
        return f"QAECHI_MASK_OUTPUT has {', '.join(unknown)}", f"use default or {','.join(KINDS)}"
    return None


def check_request(fields: list[FieldSpec]) -> None:
    """A sensitive field that cannot be covered fails the job before the document is read."""
    problem = setup_error()
    if problem:
        raise MaskingUnavailable(f"QAECHI_MASK_OUTPUT is set, but {problem[0]}. {problem[1]}")
    if any(f.sensitive for f in fields) and importlib.util.find_spec("qaechi.security") is None:
        raise MaskingUnavailable(f"a field is marked sensitive, but the security extra is not "
                                 f"installed. {INSTALL}")


class _Cover:
    """Covers one set of kinds and remembers every number it covered."""

    def __init__(self, kinds: tuple[str, ...], seen: dict[str, tuple[str, str]]) -> None:
        self.kinds = kinds
        self.seen = seen  # number as written -> (kind, covered form)

    def text(self, text: str) -> str:
        if not self.kinds or not text:
            return text
        from qaechi.security import find, mask

        covered = mask(text, self.kinds)
        # mask() keeps the length, so a match's span in the text is its span in the result.
        for m in find(text, self.kinds):
            self.seen.setdefault(text[m.start:m.end], (m.kind, covered[m.start:m.end]))
        return covered


def _digits(text: str) -> str:
    return "".join(c for c in text if c.isdigit())


def _known(text: str, seen: dict[str, tuple[str, str]]) -> str:
    """`text` with the numbers already covered elsewhere covered the same way."""
    for raw, (_, covered) in seen.items():
        if raw in text:
            text = text.replace(raw, covered)
    return text


def _value(value: Any, cover: _Cover, seen: dict[str, tuple[str, str]]) -> Any:
    """A sensitive value with its ID numbers covered; the value as read when it has none.

    The model may write a number without its hyphens (1234567891 for 123-45-67891), which the
    detector does not take for a number, so a value whose digits are those of a number found in
    its quote is covered digit by digit.
    """
    if value is None or isinstance(value, bool):
        return value
    text = str(value)
    out = _known(cover.text(text), seen)
    if out == text:
        digits = _digits(text)
        for raw, (_, covered) in seen.items():
            if digits and _digits(raw) == digits:
                out = "".join(c for r, c in zip(raw, covered, strict=True) if r.isdigit())
                break
    return value if out == text else out


def _walk(data: Any, fix: Any) -> Any:
    if isinstance(data, str):
        return fix(data)
    if isinstance(data, list):
        return [_walk(v, fix) for v in data]
    if isinstance(data, dict):
        return {k: _walk(v, fix) for k, v in data.items()}
    return data


def apply(result: Extraction, fields: list[FieldSpec]) -> dict[str, int]:
    """Cover ID numbers in `result` in place. Returns the distinct numbers covered, by kind."""
    kinds = config.mask_output()
    sensitive = {f.name for f in fields if f.sensitive}
    if not kinds and not sensitive:
        return {}
    seen: dict[str, tuple[str, str]] = {}
    general = _Cover(kinds, seen)
    # A sensitive field is covered for every default kind, also when QAECHI_MASK_OUTPUT is empty
    # or names only some of them: the caller asked.
    strict = _Cover(tuple(dict.fromkeys((*kinds, *config.MASK_KINDS))), seen)

    def quote(fv: FieldValue | None, fix: Any) -> None:
        if fv is not None and fv.provenance is not None:
            covered = fix(fv.provenance.quote)
            if covered != fv.provenance.quote:
                fv.provenance = fv.provenance.model_copy(update={"quote": covered, "masked": True})

    # Sensitive fields first: the numbers found there are then covered in every other quote.
    for name in sensitive:
        quote(result.fields.get(name), strict.text)
    for name in sensitive:
        fv = result.fields.get(name)
        if fv is None:
            continue
        covered = _value(fv.value, strict, seen)
        if covered is not fv.value:
            fv.value = covered
            if fv.provenance is not None:
                fv.provenance = fv.provenance.model_copy(update={"masked": True})

    def fix(text: str) -> str:
        return _known(general.text(text), seen)

    for name, fv in result.fields.items():
        if name not in sensitive:
            quote(fv, fix)
    for line in result.lines:
        quote(line.amount, fix)
    quote(result.total, fix)
    for line in result.lines:
        line.label = fix(line.label)
    if seen:
        result.notes = [fix(n) for n in result.notes]
        result.payload = _walk(result.payload, fix)
    return dict(Counter(kind for kind, _ in seen.values()))


def note(counts: dict[str, int]) -> str | None:
    if not counts:
        return None
    shown = ", ".join(f"{n} {kind}" for kind, n in counts.items())
    return f"masked in the stored result: {shown}; the quote check ran before"
