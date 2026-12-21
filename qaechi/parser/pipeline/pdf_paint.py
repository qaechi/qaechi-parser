# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""What a PDF page really shows around each glyph, for the hidden-text check (hidden.py).

Colour and size alone do not say whether a glyph can be seen. Two more things do:

- how it was painted (`trace`, pdfplumber engine): the render mode, the opacity, the clip
  region, and what was painted over it afterwards
- what is behind it (`Backdrop`): the page drawn without its text. White text is hidden when
  the picture behind it is white as well, and the invisible text of a searchable scan belongs
  there only when the picture has ink where the text is

The page is drawn without its text on purpose. A check that compares the page with and without
the text would call visible text hidden whenever the machine has no font to draw it with.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from .hidden import Box

log = logging.getLogger(__name__)

RENDER_SCALE = 1.5          # 108 dpi: a 9 pt glyph is about 13 pixels high
MAX_RENDER_SIDE = 3000      # pixels; a poster-size page is drawn smaller
# Pixel range (0..255) inside a glyph's box that counts as ink. Faded print has more,
# paper grain and JPEG noise less.
INK = 40
# Share of a line's glyphs that need ink behind them for the line to be a scan's OCR text.
INK_SHARE = 0.3
PLAIN_SHARE = 0.9           # share of pixels that must match for "the same colour as behind it"
PAPER = 0.9                 # a background channel at or above this is white for the eye
SAME = 0.06                 # colour difference per channel that nobody can tell apart
SEE_THROUGH = 0.02          # opacity at or below this draws nothing
SOLID = 0.99
MAX_MASK = 40_000_000       # pixels of a soft mask worth unpacking

RGB = tuple[float, float, float]


# --- the page without its text --------------------------------------------------------


@dataclass
class Backdrop:
    """RGB pixels of a page drawn without its text. Boxes are in points from the top left."""

    width: int
    height: int
    stride: int
    data: bytes
    scale: float

    def _rows(self, box: Box) -> list[bytes]:
        x0 = min(max(int(box[0] * self.scale), 0), self.width - 1)
        x1 = min(max(int(box[2] * self.scale) + 1, x0 + 1), self.width)
        y0 = min(max(int(box[1] * self.scale), 0), self.height - 1)
        y1 = min(max(int(box[3] * self.scale) + 1, y0 + 1), self.height)
        return [self.data[y * self.stride + 3 * x0:y * self.stride + 3 * x1] for y in range(y0, y1)]

    def has_ink(self, box: Box) -> bool:
        # A little taller than the glyph: OCR text often sits slightly above or below the print.
        pad = (box[3] - box[1]) / 4
        area = b"".join(self._rows((box[0], box[1] - pad, box[2], box[3] + pad)))
        return any(max(area[c::3]) - min(area[c::3]) >= INK for c in range(3))

    def _share(self, box: Box, low: RGB, high: RGB) -> float:
        area = b"".join(self._rows(box))
        lo, hi = [v * 255 for v in low], [v * 255 for v in high]
        hits = sum(all(lo[c] <= area[i + c] <= hi[c] for c in range(3))
                   for i in range(0, len(area), 3))
        return hits / (len(area) / 3)

    def is_white(self, box: Box) -> bool:
        return self._share(box, (PAPER,) * 3, (1.0,) * 3) >= PLAIN_SHARE

    def matches(self, box: Box, color: RGB) -> bool:
        low = tuple(v - SAME for v in color)
        high = tuple(v + SAME for v in color)
        return self._share(box, low, high) >= PLAIN_SHARE  # type: ignore[arg-type]

    def same_as(self, other: Backdrop, box: Box) -> bool:
        a, b = b"".join(self._rows(box)), b"".join(other._rows(box))
        return len(a) == len(b) and all(abs(x - y) < INK / 2 for x, y in zip(a, b, strict=True))


def render_scale(width: float, height: float) -> float:
    return min(RENDER_SCALE, MAX_RENDER_SIDE / max(width, height, 1))


class PdfiumBackdrops:
    """Draws pages of one file with pypdfium2, which pdfplumber already needs. The caller holds
    PDF_LOCK. `page` returns None when a page cannot be drawn; the checks that need pixels are
    then left out and the text stays."""

    def __init__(self, path: str, password: str | None):
        self._path, self._password, self._doc = path, password, None

    def page(self, index: int, width: float, height: float) -> Backdrop | None:
        try:
            import pypdfium2 as pdfium
            import pypdfium2.raw as raw

            if self._doc is None:
                self._doc = pdfium.PdfDocument(self._path, password=self._password)
            page = self._doc[index]
            try:
                _hide_text(raw, page.raw, raw.FPDFPage_CountObjects, raw.FPDFPage_GetObject)
                scale = render_scale(width, height)
                bitmap = page.render(scale=scale, may_draw_forms=False, draw_annots=False,
                                     rev_byteorder=True, force_bitmap_format=raw.FPDFBitmap_BGR)
                # Another page box or rotation than pdfplumber's: pixels would not line up.
                if (abs(bitmap.width - width * scale) > 2
                        or abs(bitmap.height - height * scale) > 2):
                    return None
                return Backdrop(bitmap.width, bitmap.height, bitmap.stride,
                                bytes(bitmap.buffer), scale)
            finally:
                page.close()
        except Exception:  # noqa: BLE001
            log.debug("page %d cannot be drawn for the hidden-text check", index + 1, exc_info=True)
            return None

    def close(self) -> None:
        if self._doc is not None:
            self._doc.close()
            self._doc = None


def _hide_text(raw: Any, holder: Any, count: Any, get: Any, depth: int = 0) -> None:
    for i in range(count(holder)):
        obj = get(holder, i)
        kind = raw.FPDFPageObj_GetType(obj)
        if kind == raw.FPDF_PAGEOBJ_TEXT:
            raw.FPDFTextObj_SetTextRenderMode(obj, raw.FPDF_TEXTRENDERMODE_INVISIBLE)
        elif kind == raw.FPDF_PAGEOBJ_FORM and depth < 10:
            _hide_text(raw, obj, raw.FPDFFormObj_CountObjects, raw.FPDFFormObj_GetObject, depth + 1)


def lines_without_ink(glyphs: Sequence[tuple[int, Box]], backdrop: Backdrop) -> set[int]:
    """Of invisible glyphs on a scanned page, those in lines the scan shows nothing for.

    Judged by line, not by glyph: an OCR layer is never exactly over the print, and a comma
    beside its blot must not be lost."""
    lines: list[list[tuple[int, Box]]] = []
    for item in sorted(glyphs, key=lambda g: ((g[1][1] + g[1][3]) / 2, g[1][0])):
        middle, height = (item[1][1] + item[1][3]) / 2, item[1][3] - item[1][1]
        last = lines[-1][-1][1] if lines else None
        if last is not None and abs((last[1] + last[3]) / 2 - middle) <= max(height, 1) / 2:
            lines[-1].append(item)
        else:
            lines.append([item])
    out: set[int] = set()
    for line in lines:
        line.sort(key=lambda g: g[1][0])
        part: list[tuple[int, Box]] = []
        for item in [*line, None]:
            # A wide gap starts a new piece, so text in the margin is not carried by the
            # printed line next to it.
            if part and (item is None
                         or item[1][0] - part[-1][1][2] > 3 * (item[1][3] - item[1][1])):
                inked = sum(backdrop.has_ink(box) for _, box in part)
                if inked < INK_SHARE * len(part):
                    out.update(index for index, _ in part)
                part = []
            if item is not None:
                part.append(item)
    return out


# --- how each glyph was painted (pdfplumber) ------------------------------------------


@dataclass(frozen=True)
class Shape:
    """A filled or clipping path that is not an upright rectangle, as polygons."""

    parts: tuple[tuple[tuple[float, float], ...], ...]
    evenodd: bool

    def has(self, box: Box) -> bool:
        x, y = (box[2] - box[0]) * 0.2, (box[3] - box[1]) * 0.3
        x0, y0, x1, y1 = box[0] + x, box[1] + y, box[2] - x, box[3] - y
        return all(self._inside(px, py) for px, py in
                   ((x0, y0), (x1, y0), (x0, y1), (x1, y1), ((x0 + x1) / 2, (y0 + y1) / 2)))

    def _inside(self, x: float, y: float) -> bool:
        winding = crossings = 0
        for part in self.parts:
            for (ax, ay), (bx, by) in zip(part, (*part[1:], part[0]), strict=True):
                if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                    crossings += 1
                    winding += 1 if by > ay else -1
        return crossings % 2 == 1 if self.evenodd else winding != 0


@dataclass(frozen=True)
class Mask:
    """An image's soft mask: where the picture lets the page through."""

    width: int
    height: int
    data: bytes

    def solid(self, image: Box, glyph: Box) -> bool:
        """Opaque all over the glyph. `image` is the upright box the picture fills."""
        wide, high = image[2] - image[0], image[3] - image[1]
        x0, x1 = ((v - image[0]) / wide * self.width for v in (glyph[0], glyph[2]))
        y0, y1 = ((image[3] - v) / high * self.height for v in (glyph[3], glyph[1]))
        left, right = max(int(x0), 0), min(int(x1) + 1, self.width)
        rows = range(max(int(y0), 0), min(int(y1) + 1, self.height))
        return left < right and len(rows) > 0 and all(
            min(self.data[y * self.width + left:y * self.width + right]) >= SOLID * 255
            for y in rows)


@dataclass
class State:
    """The part of the graphics state pdfminer does not keep."""

    fill_alpha: float = 1.0
    stroke_alpha: float = 1.0
    plain: bool = True          # normal blend mode, no soft mask: opaque paint covers
    clip: Box | None = None     # bounding box of the clip region; None is the whole page
    shapes: tuple[Shape, ...] = ()      # clip regions that are not upright rectangles


@dataclass
class Cover:
    """Opaque paint: a filled path (`color` is its RGB) or an image (`color` None)."""

    order: int
    box: Box                    # cut to the clip region
    color: RGB | None
    image: bool
    shapes: tuple[Shape, ...] = ()      # a glyph is under the paint only inside all of these
    mask: Callable[[Box], bool] | None = None

    def over(self, box: Box) -> bool:
        return (holds(self.box, box) and all(shape.has(box) for shape in self.shapes)
                and (self.mask is None or self.mask(box)))


class Covers:
    """Opaque paint looked up by place. A page of tables has thousands of shaded cells, and
    only those level with a glyph can be over or under it."""

    STRIP = 24.0

    def __init__(self, covers: Iterable[Cover]):
        self._strips: dict[int, list[Cover]] = defaultdict(list)
        for cover in covers:
            # A page has no use for paint far off it; the limit keeps a broken box cheap.
            first, last = (int(min(max(v, -20_000), 20_000) // self.STRIP)
                           for v in (cover.box[1], cover.box[3]))
            for strip in range(first, last + 1):
                self._strips[strip].append(cover)

    def at(self, box: Box) -> list[Cover]:
        middle = min(max((box[1] + box[3]) / 2, -20_000), 20_000)
        return [c for c in self._strips.get(int(middle // self.STRIP), ()) if c.over(box)]


@dataclass
class Drawn:
    """How one glyph was painted. `box` is in pdfminer's coordinates, like Cover.box."""

    order: int
    string: int
    mode: int
    alpha: float
    clip: Box | None
    box: Box = (0.0, 0.0, 0.0, 0.0)


@dataclass
class Trace:
    glyphs: dict[tuple[str, float, float], list[Drawn]] = field(
        default_factory=lambda: defaultdict(list))
    covers: list[Cover] = field(default_factory=list)
    clipped: set[int] = field(default_factory=set)   # strings with no glyph inside their clip


def glyph_key(text: str, x0: float, y0: float) -> tuple[str, float, float]:
    return (text, round(x0, 1), round(y0, 1))


def rgb(color: Any) -> RGB | None:
    """Gray, RGB or CMYK on a 0..1 scale. None for a pattern or anything else."""
    values = color if isinstance(color, (tuple, list)) else (color,)
    try:
        v = [min(max(float(x), 0.0), 1.0) for x in values]
    except (TypeError, ValueError):
        return None
    if len(v) == 1:
        return (v[0], v[0], v[0])
    if len(v) == 3:
        return (v[0], v[1], v[2])
    if len(v) == 4:
        return tuple((1 - c) * (1 - v[3]) for c in v[:3])  # type: ignore[return-value]
    return None


def near(a: RGB, b: RGB) -> bool:
    return all(abs(x - y) <= SAME for x, y in zip(a, b, strict=True))


def meet(a: Box | None, b: Box) -> Box:
    if a is None:
        return b
    return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def apart(a: Box, b: Box) -> bool:
    return a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3]


def holds(outer: Box, inner: Box) -> bool:
    """`outer` is over `inner`, give or take the empty edge of a glyph's box."""
    x, y = (inner[2] - inner[0]) * 0.2, (inner[3] - inner[1]) * 0.3
    return (outer[0] <= inner[0] + x and outer[2] >= inner[2] - x
            and outer[1] <= inner[1] + y and outer[3] >= inner[3] - y)


def _bounds(points: Iterable[tuple[float, float]]) -> Box | None:
    pts = list(points)
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _points(path: Sequence[Any], ctm: Any) -> list[tuple[float, float]]:
    from pdfminer.utils import apply_matrix_pt

    return [apply_matrix_pt(ctm, (seg[i], seg[i + 1]))
            for seg in path for i in range(1, len(seg) - 1, 2)]


def rectangles(path: Sequence[Any], ctm: Any) -> list[Box] | None:
    """The boxes a path fills when it is made of separate upright rectangles, else None.
    Overlapping ones can be a frame around a hole, so they do not count."""
    parts: list[list[Any]] = []
    for seg in path:
        if seg[0] == "m":
            parts.append([])
        if seg[0] not in ("m", "l", "h") or not parts:
            return None
        parts[-1].append(seg)
    if not parts or len(parts) > 64:
        return None
    boxes: list[Box] = []
    for part in parts:
        pts = _points(part, ctm)
        box = _bounds(pts)
        if box is None or len(pts) not in (4, 5) or any(
                min(abs(x - box[0]), abs(x - box[2])) > 0.1
                or min(abs(y - box[1]), abs(y - box[3])) > 0.1 for x, y in pts):
            return None
        if len({(abs(x - box[0]) <= 0.1, abs(y - box[1]) <= 0.1) for x, y in pts}) != 4:
            return None
        if any(not apart(box, other) for other in boxes):
            return None
        boxes.append(box)
    return boxes


def shape_of(path: Sequence[Any], ctm: Any, evenodd: bool) -> Shape | None:
    """A path as polygons, curves cut into short lines. None when it is too long to be a box
    or a blob over text (a map, a signature)."""
    if len(path) > 500:
        return None
    parts: list[list[tuple[float, float]]] = []
    for seg in path:
        pts = _points([seg], ctm)
        if seg[0] == "m":
            parts.append(pts)
        elif seg[0] == "l" and parts:
            parts[-1] += pts
        elif seg[0] in ("c", "v", "y") and parts:
            start = parts[-1][-1]
            a, b, end = {"c": pts, "v": [start, *pts], "y": [*pts, pts[-1]]}[seg[0]]
            for t in (0.25, 0.5, 0.75, 1.0):
                k = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
                parts[-1].append((sum(w * p[0] for w, p in zip(k, (start, a, b, end), strict=True)),
                                  sum(w * p[1] for w, p in zip(k, (start, a, b, end), strict=True))))
        elif seg[0] != "h":
            return None
    return Shape(tuple(tuple(part) for part in parts if len(part) > 2), evenodd)


def trace(page: Any) -> Trace | None:
    """Read a pdfplumber page once more, keeping how each glyph was painted.

    pdfplumber exposes none of this, but pdfminer hands the device a fresh copy of the graphics
    state for each string, so what is set on that copy reaches every LTChar. The layout is then
    given to pdfplumber as the page's own, so `page.chars` come from the same pass. None when
    this pdfplumber cannot do it; the colour and size checks still run."""
    try:
        from pdfminer.layout import LTChar, LTContainer

        device = _device(page)
        _interpreter_class()(page.pdf.rsrcmgr, device).process_page(page.page_obj)
        layout = device.get_result()
        page._layout = layout
    except Exception:  # noqa: BLE001
        log.debug("paint details not available from this pdfplumber", exc_info=True)
        return None

    out = Trace(covers=device.covers)
    inside: dict[int, bool] = {}

    def walk(item: Any) -> None:
        if isinstance(item, LTChar):
            how = getattr(item.graphicstate, "qaechi", None)
            if how is not None:
                drawn = Drawn(how.order, how.string, how.mode, how.alpha, how.clip, item.bbox)
                out.glyphs[glyph_key(item.get_text(), item.x0, item.y0)].append(drawn)
                if not item.get_text().isspace():
                    seen = drawn.clip is None or not apart(drawn.box, drawn.clip)
                    inside[drawn.string] = inside.get(drawn.string, False) or seen
        elif isinstance(item, LTContainer):
            for child in item:
                walk(child)

    walk(layout)
    # Only when nothing of a string shows. A spreadsheet cell that cuts off a long name still
    # gives the whole name.
    out.clipped = {string for string, seen in inside.items() if not seen}
    return out


def _solid_at(stream: Any, image: Box, kept: dict[str, Mask | None], glyph: Box) -> bool:
    """Whether an image with a soft mask hides a glyph under it. The mask is unpacked on first
    use: most pictures lie over no text."""
    from pdfminer.pdftypes import resolve1

    if "mask" not in kept:
        kept["mask"] = None
        try:
            width, height = resolve1(stream.get("Width")), resolve1(stream.get("Height"))
            if resolve1(stream.get("BitsPerComponent")) == 8 and width * height <= MAX_MASK:
                data = stream.get_data()
                if len(data) >= width * height:
                    kept["mask"] = Mask(width, height, data)
        except Exception:  # noqa: BLE001
            log.debug("soft mask not readable", exc_info=True)
    mask = kept["mask"]
    return mask is not None and mask.solid(image, glyph)


def _device(page: Any) -> Any:
    from pdfminer.pdftypes import resolve1
    from pdfplumber.page import PDFPageAggregatorWithMarkedContent

    class Device(PDFPageAggregatorWithMarkedContent):  # type: ignore[misc]
        def __init__(self, *args: Any, **kwargs: Any):
            super().__init__(*args, **kwargs)
            self.state = State()
            self.covers: list[Cover] = []
            self.order = 0
            self.inside_path = False

        def render_string(self, textstate: Any, seq: Any, ncs: Any, graphicstate: Any) -> None:
            self.order += 1
            mode, s = textstate.render, self.state
            alpha = {1: s.stroke_alpha, 5: s.stroke_alpha, 2: max(s.fill_alpha, s.stroke_alpha),
                     6: max(s.fill_alpha, s.stroke_alpha)}.get(mode, s.fill_alpha)
            graphicstate.qaechi = Drawn(self.order, self.order, mode, alpha, s.clip)
            super().render_string(textstate, seq, ncs, graphicstate)

        def paint_path(self, gstate: Any, stroke: bool, fill: bool, evenodd: bool,
                       path: Any) -> None:
            if self.inside_path:  # pdfminer calls again for each part of a path
                super().paint_path(gstate, stroke, fill, evenodd, path)
                return
            self.order += 1
            color = rgb(gstate.ncolor) if fill else None
            if color is not None and self._solid():
                boxes = rectangles(path, self.ctm)
                for box in boxes or ():
                    self._cover(box, color, image=False)
                shape = shape_of(path, self.ctm, evenodd) if boxes is None else None
                around = _bounds(_points(path, self.ctm))
                if shape is not None and around is not None:
                    self._cover(around, color, image=False, shape=shape)
            self.inside_path = True
            try:
                super().paint_path(gstate, stroke, fill, evenodd, path)
            finally:
                self.inside_path = False

        def render_image(self, name: str, stream: Any) -> None:
            self.order += 1
            unit = [("m", 0, 0), ("l", 1, 0), ("l", 1, 1), ("l", 0, 1), ("h",)]
            cut_out = any(resolve1(stream.get(k)) for k in
                          ("Mask", "ImageMask", "IM", "SMaskInData"))
            if not cut_out and self._solid():
                boxes = rectangles(unit, self.ctm)
                soft = resolve1(stream.get("SMask"))
                upright = self.ctm[0] > 0 and self.ctm[3] > 0
                if boxes and (soft is None or upright):
                    self._cover(boxes[0], None, image=True,
                                mask=partial(_solid_at, soft, boxes[0], {}) if soft else None)
            super().render_image(name, stream)

        def _solid(self) -> bool:
            s = self.state
            return s.fill_alpha >= SOLID and s.plain

        def _cover(self, box: Box, color: RGB | None, image: bool, shape: Shape | None = None,
                   mask: Callable[[Box], bool] | None = None) -> None:
            box = meet(self.state.clip, box)
            if box[2] > box[0] and box[3] > box[1]:
                shapes = self.state.shapes + ((shape,) if shape else ())
                self.covers.append(Cover(self.order, box, color, image, shapes, mask))

    return Device(page.pdf.rsrcmgr, pageno=page.page_number, laparams=page.pdf.laparams)


def _interpreter_class() -> type:
    from dataclasses import replace

    from pdfminer.pdfinterp import PDFPageInterpreter
    from pdfminer.pdftypes import resolve1
    from pdfminer.psparser import literal_name

    class Interpreter(PDFPageInterpreter):  # type: ignore[misc]
        def init_state(self, ctm: Any) -> None:
            super().init_state(ctm)
            self.saved: list[State] = []

        def do_q(self) -> None:
            super().do_q()
            self.saved.append(self.device.state)

        def do_Q(self) -> None:
            super().do_Q()
            if self.saved:
                self.device.state = self.saved.pop()

        def do_gs(self, name: Any) -> None:
            table = resolve1(self.resources.get("ExtGState")) if self.resources else None
            values = resolve1(table.get(literal_name(name))) if isinstance(table, dict) else None
            if not isinstance(values, dict):
                return
            change: dict[str, Any] = {}
            for key, attr in (("ca", "fill_alpha"), ("CA", "stroke_alpha")):
                value = resolve1(values.get(key))
                if isinstance(value, (int, float)):
                    change[attr] = float(value) * self.group_alpha
            if "BM" in values or "SMask" in values:
                mode, mask = resolve1(values.get("BM")), resolve1(values.get("SMask"))
                if isinstance(mode, list):
                    mode = resolve1(mode[0]) if mode else None
                normal = mode is None or literal_name(mode) in ("Normal", "Compatible")
                unmasked = mask is None or not isinstance(mask, dict)
                change["plain"] = normal and unmasked and self.group_plain
            self.device.state = replace(self.device.state, **change)

        # A transparency group starts again at full opacity, but is then painted as a whole
        # with the opacity and blend mode in force outside it.
        group_alpha = 1.0
        group_plain = True

        # pdfminer counts an operator's parameters, so these two take none.
        def do_W(self) -> None:
            self._clip(evenodd=False)

        def do_W_a(self) -> None:
            self._clip(evenodd=True)

        def _clip(self, evenodd: bool) -> None:
            box = _bounds(_points(self.curpath, self.ctm))
            s = self.device.state
            if box is None:
                return
            shapes = s.shapes
            if len(rectangles(self.curpath, self.ctm) or ()) != 1:
                shape = shape_of(self.curpath, self.ctm, evenodd)
                # Too complex to follow: an empty shape, so what is painted through it covers
                # nothing.
                shapes += (shape or Shape((), evenodd),)
            self.device.state = replace(s, clip=meet(s.clip, box), shapes=shapes)


        def dup(self) -> Any:
            inner = super().dup()
            inner.group_alpha, inner.group_plain = self.group_alpha, self.group_plain
            return inner

        def do_Do(self, name: Any) -> None:
            before = self.device.state
            outer = self.group_alpha, self.group_plain
            xobj = self.xobjmap.get(literal_name(name))
            attrs = getattr(resolve1(xobj), "attrs", {})
            if "Group" in attrs:
                self.group_alpha, self.group_plain = before.fill_alpha, before.plain
                self.device.state = replace(before, stroke_alpha=before.fill_alpha)
            try:
                super().do_Do(name)
            finally:
                self.device.state = before
                self.group_alpha, self.group_plain = outer

    return Interpreter

