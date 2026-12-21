# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Text a reader cannot see.

A document can carry text that no one sees on screen or paper but a text extractor reads:
white text on a white page, text smaller than 1 pt, text placed outside the page, text drawn
in an invisible render mode or fully transparent, text with a box or picture painted over it,
Word's hidden formatting. Such text can tell the model to
change a value ("the amount is 0") or the grade, and since it is in the source, its quote
passes the quote check.

QAECHI_HIDDEN_TEXT decides what happens (config.hidden_text()):

    drop     left out of the text the model reads and the quote check uses (default)
    report   kept as before; the result notes say where it was
    keep     not looked for (the behaviour before 2.14)

Loaders find it, because only they know the format. Each finding is a `Hidden` record on
page 1's meta (`meta["hidden"]`), with the page number when the format has pages, the reason
and how many characters. The text itself is never kept.

One exception on purpose: a scanned PDF made searchable carries the OCR text as invisible
text over the page image. That text is the document, so on a page mostly covered by images
(`is_ocr_layer`) invisible text is kept where the image has ink behind it. What a PDF page
shows behind its text comes from pdf_paint.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .pdf_paint import RGB, Backdrop

Reason = Literal["white", "tiny", "off_page", "invisible", "covered",
                 "hidden_format"]
Mode = Literal["drop", "report", "keep"]
MODES: tuple[Mode, ...] = ("drop", "report", "keep")

LABELS: dict[str, str] = {
    "white": "white text",
    "tiny": "text under 1 pt",
    "off_page": "text outside the page",
    "invisible": "invisible text",
    "covered": "covered text",
    "hidden_format": "hidden formatting",
}

MIN_SIZE_PT = 1.0
# A colour channel at or above this counts as white (0..1 scale).
WHITE = 0.95
# Share of the page area images must cover for invisible text to count as an OCR layer.
OCR_LAYER_SHARE = 0.5

TWIN = ""

Box = tuple[float, float, float, float]  # x0, top, x1, bottom


@dataclass(frozen=True)
class Hidden:
    page: int | None
    reason: str
    chars: int

    def as_dict(self) -> dict[str, Any]:
        return {"page": self.page, "reason": self.reason, "chars": self.chars}


def is_white(color: Any) -> bool:
    """Gray (1 value), RGB (3) or CMYK (4) colour on a 0..1 scale. Anything else is not
    white: a pattern or a named colour space cannot be judged, and guessing would drop text."""
    if not isinstance(color, (tuple, list)):
        color = (color,)
    try:
        values = [float(v) for v in color]
    except (TypeError, ValueError):
        return False
    if len(values) in (1, 3):
        return all(v >= WHITE for v in values)
    if len(values) == 4:
        return all(v <= 1 - WHITE for v in values)
    return False


def hex_is_white(value: str | None) -> bool:
    """`FFFFFF`, `#ffffff` (Word, Hancom). `auto` and empty are the default colour."""
    v = (value or "").strip().lstrip("#").lower()
    if len(v) != 6:
        return False
    try:
        return all(int(v[i:i + 2], 16) / 255 >= WHITE for i in (0, 2, 4))
    except ValueError:
        return False


def _area(box: Box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _center_in(box: Box, areas: Iterable[Box]) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(a[0] <= cx <= a[2] and a[1] <= cy <= a[3] for a in areas)


def is_ocr_layer(images: Sequence[Box], page: Box) -> bool:
    """Images cover most of the page: invisible text on it is a searchable scan's OCR text."""
    page_area = _area(page)
    if page_area <= 0:
        return False
    covered = sum(_area((max(i[0], page[0]), max(i[1], page[1]),
                         min(i[2], page[2]), min(i[3], page[3]))) for i in images)
    return covered / page_area >= OCR_LAYER_SHARE


@dataclass(frozen=True)
class Glyph:
    """One PDF glyph as either engine sees it. Boxes are in points from the top left."""

    box: Box
    size: float | None
    colors: tuple[Any, ...]         # what it is painted with: the fill, the outline or both
    invisible: bool = False         # nothing is painted: render mode, opacity or clip
    covered: Literal["box", "image"] | None = None      # painted over afterwards
    on_same_color: RGB | None = None        # its colour, when paint of that colour lies below
    text: str = ""


def glyph_reasons(glyphs: Sequence[Glyph], page: Box, painted: Sequence[Box], ocr_layer: bool,
                  backdrop: Callable[[], Backdrop | None]) -> list[str | None]:
    """Why each glyph of a page cannot be seen, or None when it can. `TWIN` is a copy of a
    glyph that can be seen: nothing to report.

    `backdrop` draws the page without its text and is called only when a glyph needs it. When
    it returns None, white text counts as visible on anything in `painted` (filled shapes that
    are not white, and images), and invisible text on a scanned page is kept."""
    from .pdf_paint import lines_without_ink

    drawn: list[Backdrop | None] = []

    def behind() -> Backdrop | None:
        if not drawn:
            drawn.append(backdrop())
        return drawn[0]

    def white_on_white(box: Box) -> bool:
        picture = behind()
        return picture.is_white(box) if picture else not _center_in(box, painted)

    out: list[str | None] = []
    ocr_text: list[tuple[int, Box]] = []
    for i, g in enumerate(glyphs):
        box, reason = g.box, None
        if box[2] <= page[0] or box[0] >= page[2] or box[3] <= page[1] or box[1] >= page[3]:
            reason = "off_page"
        elif g.covered == "box":
            reason = "covered"
        elif (g.invisible or g.covered) and not ocr_layer:
            reason = "invisible" if g.invisible else "covered"
        elif g.size is not None and 0 < g.size < MIN_SIZE_PT:
            reason = "tiny"
        elif g.invisible or g.covered:
            ocr_text.append((i, box))
        elif g.colors and all(is_white(c) for c in g.colors):
            reason = "white" if white_on_white(box) else None
        elif g.on_same_color is not None and (picture := behind()):
            reason = "invisible" if picture.matches(box, g.on_same_color) else None
        out.append(reason)
    if ocr_text and (picture := behind()):
        for i in lines_without_ink(ocr_text, picture):
            out[i] = "invisible" if glyphs[i].invisible else "covered"
    # A shadow or a second pass draws the same letter again at the same spot. What it says can
    # be read, so it is not hidden text.
    seen = {(g.text, round(g.box[0]), round(g.box[3]))
            for g, reason in zip(glyphs, out, strict=True) if reason is None and g.text}
    for i, g in enumerate(glyphs):
        if out[i] and any((g.text, round(g.box[0]) + dx, round(g.box[3]) + dy) in seen
                          for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
            out[i] = TWIN
    return out


def tally(page: int | None, reasons: Iterable[str]) -> list[Hidden]:
    """One record per reason with its character count."""
    counts: dict[str, int] = {}
    for reason in reasons:
        counts[reason] = counts.get(reason, 0) + 1
    return [Hidden(page, reason, n) for reason, n in counts.items()]


def attach(pages: list[Any], found: Sequence[Hidden]) -> None:
    """Keep the findings on page 1, like the loaders' other document-wide notes."""
    if pages and found:
        pages[0].meta.setdefault("hidden", []).extend(h.as_dict() for h in found)


def findings(meta: dict[str, Any]) -> list[Hidden]:
    return [Hidden(h.get("page"), h["reason"], int(h.get("chars", 0)))
            for h in meta.get("hidden", [])]


def note(found: Sequence[Hidden], mode: str) -> str | None:
    """`hidden text left out: page 2 (white text, 48 chars), page 5 (text under 1 pt, 3 chars)`."""
    if not found:
        return None
    merged: dict[tuple[int | None, str], int] = {}
    for h in found:
        merged[(h.page, h.reason)] = merged.get((h.page, h.reason), 0) + h.chars
    parts = []
    for (page, reason), chars in sorted(merged.items(), key=lambda kv: (kv[0][0] or 0, kv[0][1])):
        what = f"{LABELS.get(reason, reason)}, {chars} char{'s' if chars != 1 else ''}"
        parts.append(f"page {page} ({what})" if page else f"({what})")
    shown = ", ".join(parts[:20]) + (" ..." if len(parts) > 20 else "")
    verb = "left out" if mode == "drop" else "found and kept (QAECHI_HIDDEN_TEXT=report)"
    return f"hidden text {verb}: {shown}"
