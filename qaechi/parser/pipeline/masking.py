# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""ID numbers stay here when a document goes to a model (QAECHI_MASK_FOR_MODEL).

Before a call each number becomes a placeholder such as [BRN#1]; in the answer the number is
put back. The quote check then runs on the restored quote and the page as it was loaded, so it
means the same with and without masking. An answer whose placeholder was changed or made up is
dropped: a wrong number in a result is worse than none.

The table belongs to one job and lives in memory only. The numbers are found by
qaechi-security (the `security` extra). When masking is asked for and cannot be done, the job
fails before anything is sent.
"""

from __future__ import annotations

import dataclasses
import importlib.util
from typing import Any, Literal

from .. import config
from .chunk import Chunk

Destination = Literal["extract", "grade", "embed"]

INSTALL = 'pip install "qaechi-parser[security]"'

PROMPT_RULE = """\
6. Marks such as [BRN#1] stand for a number that was left out. Copy a mark exactly as it is,
   brackets included, wherever the number would be the value or part of the quote.
"""


class MaskingUnavailable(RuntimeError):
    """Masking is on and cannot be done."""

    error_code = "invalid_request"


def setup_error() -> tuple[str, str] | None:
    """(what is wrong, what to do) when masking is on and cannot work."""
    if config.mask_for_model() == "off":
        return None
    if importlib.util.find_spec("qaechi.security") is None:
        return "the security extra is not installed", INSTALL
    from qaechi.security import KINDS

    unknown = sorted(set(config.mask_kinds()) - set(KINDS))
    if unknown or not config.mask_kinds():
        return (f"QAECHI_MASK_KINDS has {', '.join(unknown) or 'no kinds'}",
                f"use {','.join(KINDS)}")
    return None


def needed(destination: Destination) -> bool:
    """Is this call made, and does its text leave without ID numbers?"""
    if destination == "embed" and not config.retrieve_enabled():
        return False
    if destination == "grade" and not config.llm_available("grade"):
        return False
    mode = config.mask_for_model()
    return mode == "always" or (mode == "external" and config.external(destination))


class Masking:
    """The placeholder table of one job, shared by its extraction, grade and embedding calls."""

    def __init__(self) -> None:
        problem = setup_error()
        if problem:
            raise MaskingUnavailable(f"QAECHI_MASK_FOR_MODEL is on, but {problem[0]}. {problem[1]}")
        from qaechi.security import Pseudonymizer

        self._table = Pseudonymizer(config.mask_kinds())

    def learn(self, chunks: list[Chunk]) -> None:
        """Read the whole document first, so that a number labeled on page 5 is covered on page 1."""
        for c in chunks:
            self._table.mask(c.content)

    def chunks(self, chunks: list[Chunk]) -> list[Chunk]:
        return [dataclasses.replace(c, content=self._table.mask(c.content)) for c in chunks]

    def for_grading(self, text: str) -> str:
        # The grader compares a value with its quote, and the two may be written differently.
        return self._table.mask(text, one_way=True)

    def counts(self) -> dict[str, int]:
        """Distinct numbers covered, by kind."""
        return self._table.counts

    def restore(self, data: Any, fields: list[str], lines: bool) -> list[str]:
        """Put the numbers back into the model's answer, in place. Returns notes."""
        notes: list[str] = []
        for name in fields:
            self._restore_item(f"fields.{name}", getattr(data, name, None), "value", notes)
        if lines:
            for i, item in enumerate(getattr(data, "lines", [])):
                self._restore_item(f"lines[{i}]", item, "label", notes)
            self._restore_item("total", getattr(data, "total", None), "label", notes)
        return notes

    def _restore_item(self, name: str, item: Any, text_field: str, notes: list[str]) -> None:
        if item is None:
            return
        value = getattr(item, text_field)
        if isinstance(value, str):
            restored = self._table.restore(value)
            if restored is None:
                notes.append(f"{name}: the model changed or made up the mark for a masked number; "
                             f"the {text_field} was dropped")
                if text_field == "value":
                    item.value = item.quote = None
                    item.confidence = 0.0
                else:
                    restored = ""
            if restored is not None:
                setattr(item, text_field, restored)
        if item.quote:
            quote = self._table.restore(item.quote)
            if quote is None:
                notes.append(f"{name}: the model changed or made up the mark for a masked number "
                             "in the quote; the quote was dropped")
            item.quote = quote


def note(counts: dict[str, int]) -> str | None:
    if not counts:
        return None
    shown = ", ".join(f"{n} {kind}" for kind, n in counts.items())
    return (f"masked for the model: {shown} (QAECHI_MASK_FOR_MODEL={config.mask_for_model()}); "
            "the numbers were put back afterwards")
