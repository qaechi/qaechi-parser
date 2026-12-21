# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Loaders. Each returns pages, and page numbers travel all the way to provenance.

| Format         | Loader                            | Page            | Page.kind |
|----------------|-----------------------------------|-----------------|-----------|
| PDF (text)     | pdfplumber or pymupdf4llm, tables | PDF page        | `pdf`     |
| PPTX           | python-pptx, reading order        | slide           | `slide`   |
| XLSX / XLSM    | openpyxl, **every sheet**         | sheet           | `sheet`   |
| CSV            | stdlib, delimiter sniffed         | whole file      | `sheet`   |
| TXT / MD       | stdlib                            | whole file      | `text`    |
| HTML / MHTML   | lxml (+ trafilatura), see html.py | h1/h2 section   | `html`    |
| DOCX           | mammoth to HTML, then as HTML     | h1/h2 section   | `html`    |
| HWPX           | lxml to HTML (hwpx.py), as HTML   | h1/h2 or break  | `html`    |
| PDF (scanned)  | pypdfium2 + Tesseract, see ocr.py | PDF page        | `ocr`     |
| PNG/JPEG/TIFF  | Tesseract, see ocr.py             | image (frame)   | `ocr`     |

Rules the loaders follow (the README "Parsing rules" section lists them for users):

- PPTX: shapes are read top-to-bottom, then left-to-right, including shapes inside
  groups. The title comes first as `# title`. Tables become `| a | b |` rows, charts
  become a series/category table, speaker notes follow a `[notes]` marker.
- XLSX: every sheet, hidden ones too (marked `hidden`). Blank rows are left out of the
  text and trailing empty cells are trimmed, so a sheet formatted out to column XFD does
  not cost tokens. Whole-number floats print as integers, midnight datetimes as dates.
- PDF: a page with no text layer is kept (empty) and reported by `empty_pages`, so a
  scanned page shows up in the result notes instead of disappearing. Two engines:
  pdfplumber (MIT, the `parse` extra) and pymupdf4llm (AGPL-3.0, the opt-in `pymupdf`
  extra). `auto` uses pymupdf4llm when it is installed, so an existing install keeps
  its output; set QAECHI_PDF_ENGINE=pdfplumber to stay on permissive licenses.
- OCR (QAECHI_OCR=tesseract, the `ocr` extra): only the PDF pages with no text layer are
  read by OCR, and image files are accepted. Off by default, so a scanned page stays empty
  and an image file is refused.
"""

from __future__ import annotations

import csv
import datetime as dt
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from ..errors import UnsupportedFormat
from .hidden import Glyph, Hidden, attach, glyph_reasons, is_ocr_layer, is_white, tally

if TYPE_CHECKING:
    from .ocr import OcrSettings

log = logging.getLogger(__name__)

# PDF libraries are not thread-safe and jobs run in a thread pool.
PDF_LOCK = threading.RLock()

MAX_SHEET_ROWS = 20_000
# Rows per sheet that go into the text page. The full table stays with the parser.
MAX_SHEET_TEXT_ROWS = 300

PageKind = Literal["text", "pdf", "slide", "sheet", "html", "ocr"]


@dataclass
class Page:
    page_no: int
    text: str
    # `sheet` pages are one table and are never split by the chunker.
    kind: PageKind = "text"
    # Where the page starts inside a document without fixed pages (HTML: `#anchor` or CSS path).
    locator: str | None = None
    # Loader findings for the whole document, kept on page 1: `notes` (list of str),
    # `structuredData` (JSON-LD blocks as they were) and `ocr` (what OCR read, ocr.py).
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class SheetRows:
    index: int  # 1-based, same as Page.page_no
    name: str
    rows: list[list[object]]
    truncated: bool
    hidden: bool = False


def empty_pages(pages: list[Page]) -> list[int]:
    """Page numbers with no text. On a PDF this usually means a scanned page."""
    return [p.page_no for p in pages if not p.text.strip()]


PdfEngine = Literal["auto", "pdfplumber", "pymupdf"]
PDF_ENGINES = ("auto", "pdfplumber", "pymupdf")


def _installed(module: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(module) is not None


def pdf_engine(engine: str = "auto") -> str:
    """The engine `load_pdf` will use. Fails when the one asked for is not installed."""
    if engine not in PDF_ENGINES:
        raise ValueError(f"unknown PDF engine {engine!r}: use one of {', '.join(PDF_ENGINES)}")
    has_pymupdf = _installed("pymupdf4llm") and _installed("pymupdf")
    if engine == "pymupdf" or (engine == "auto" and has_pymupdf):
        if not has_pymupdf:
            raise ImportError('PDF engine "pymupdf" needs: pip install "qaechi-parser[pymupdf]"')
        return "pymupdf"
    if not _installed("pdfplumber"):
        raise ImportError('reading PDF needs: pip install "qaechi-parser[parse]"')
    return "pdfplumber"


def open_pdf(path: str, password: str | None = None):
    import pymupdf

    doc = pymupdf.open(path)
    # Fail loudly. An empty page list would turn into an empty result that looks valid.
    if doc.needs_pass and (not password or not doc.authenticate(password)):
        doc.close()
        raise UnsupportedFormat("encrypted PDF: set QAECHI_PDF_PASSWORD")
    return doc


def _pymupdf_hidden(doc: Any, mode: str) -> list[Hidden]:
    """Find glyphs no one can see; with `drop`, redact them in the open (in-memory) document
    so pymupdf4llm never reads them. The file on disk is not touched."""
    import pymupdf

    from .pdf_paint import SEE_THROUGH, SOLID, Cover, Covers, near, rgb

    found: list[Hidden] = []
    for page_no, page in enumerate(doc, start=1):
        # Glyphs, paint and redactions are placed on the page as it was before it was turned.
        turned = page.rotation
        page.set_rotation(0)
        r = page.rect
        box = (r.x0, r.y0, r.x1, r.y1)
        # The page's paint log: the position in it is the order things were drawn in.
        solid = [Cover(order, tuple(area), None, True)
                 for order, (kind, area) in enumerate(page.get_bboxlog()) if kind == "fill-image"]
        painted = [tuple(info["bbox"]) for info in page.get_image_info()]
        ocr_layer = is_ocr_layer(painted, box)
        for drawing in page.get_drawings():
            fill = drawing.get("fill")
            if fill is None:
                continue
            opacity = drawing.get("fill_opacity")
            opacity = 1 if opacity is None else opacity
            if not is_white(fill) and opacity > 0:
                painted.append(tuple(drawing["rect"]))
            if opacity >= SOLID:
                solid.append(Cover(drawing["seqno"], tuple(drawing["rect"]), rgb(fill), False))
        covers = Covers(solid)
        pictures = _PymupdfPictures(doc, page)
        glyphs: list[Glyph] = []
        for span in page.get_texttrace():
            order, color = span.get("seqno", 0), span.get("color")
            invisible = span.get("type") == 3 or span.get("opacity", 1) <= SEE_THROUGH
            same = rgb(color)
            for ch in span["chars"]:
                if chr(ch[0]).isspace():
                    continue
                area = tuple(ch[3])
                near_by = covers.at(area)
                above = [c for c in near_by if c.order > order]
                over: Literal["box", "image"] | None = None
                # The order says what may be covered, the pixels whether it is: a marker pen
                # lets the text through, and a frame has a hole.
                if above and pictures.unchanged(area):
                    over = "image" if all(c.image for c in above) else "box"
                below = same is not None and any(
                    c.order < order and c.color is not None and near(c.color, same)
                    for c in near_by)
                glyphs.append(Glyph(area, span.get("size"), (color,), invisible, over,
                                    same if below else None, chr(ch[0])))
        reasons = glyph_reasons(glyphs, box, painted, ocr_layer, pictures.without_text)
        found.extend(tally(page_no, [reason for reason in reasons if reason]))
        # Off the page there is nothing to redact, and redacting a copy takes the glyph it copies.
        doomed = [g.box for g, reason in zip(glyphs, reasons, strict=True)
                  if reason and reason != "off_page"]
        if mode == "drop" and doomed:
            for x0, y0, x1, y1 in doomed:
                # A small box at the glyph's centre, so a neighbour is not caught as well.
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                dx, dy = max((x1 - x0) / 4, 0.05), max((y1 - y0) / 4, 0.05)
                page.add_redact_annot(pymupdf.Rect(cx - dx, cy - dy, cx + dx, cy + dy))
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        page.set_rotation(turned)
    return found


class _PymupdfPictures:
    """One page drawn with and without its text, each on first use. None when it cannot be
    drawn; the checks that need pixels are then left out and the text stays."""

    def __init__(self, doc: Any, page: Any):
        self._doc, self._page = doc, page
        self._drawn: dict[str, Any] = {}

    def _once(self, name: str, draw: Any) -> Any:
        if name not in self._drawn:
            try:
                self._drawn[name] = draw()
            except Exception:  # noqa: BLE001
                log.debug("page cannot be drawn for the hidden-text check", exc_info=True)
                self._drawn[name] = None
        return self._drawn[name]

    def _draw(self, page: Any) -> Any:
        import pymupdf

        from .pdf_paint import Backdrop, render_scale

        scale = render_scale(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB,
                              alpha=False, annots=False)
        return Backdrop(pix.width, pix.height, pix.stride, bytes(pix.samples), scale)

    def without_text(self) -> Any:
        return self._once("without", self._draw_without_text)

    def _draw_without_text(self) -> Any:
        import pymupdf

        copy = pymupdf.open()
        try:
            copy.insert_pdf(self._doc, from_page=self._page.number, to_page=self._page.number,
                            annots=False)
            page = copy[0]
            page.add_redact_annot(page.rect, fill=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
            return self._draw(page)
        finally:
            copy.close()

    def unchanged(self, box: Any) -> bool:
        """The page looks the same there with and without the text."""
        shown = self._once("with", lambda: self._draw(self._page))
        bare = self.without_text()
        return shown is not None and bare is not None and shown.same_as(bare, box)


def _load_pdf_pymupdf(path: str, password: str | None, hidden: str = "keep") -> list[Page]:
    import pymupdf4llm

    doc = open_pdf(path, password)
    try:
        found = _pymupdf_hidden(doc, hidden) if hidden != "keep" else []
        # page_chunks keeps page boundaries, which provenance.page depends on.
        raw = pymupdf4llm.to_markdown(doc=doc, page_chunks=True, force_text=True)
    finally:
        doc.close()
    pages = [Page(page_no=i, text=p.get("text", ""), kind="pdf")
             for i, p in enumerate(raw, start=1)]
    attach(pages, found)
    return pages


def _wrong_password(exc: BaseException) -> bool:
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    # pdfplumber wraps pdfminer errors, so look down the chain.
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, PDFPasswordIncorrect) or any(
                isinstance(a, PDFPasswordIncorrect) for a in getattr(seen, "args", ())):
            return True
        seen = seen.__cause__ or seen.__context__
    return False


def _pdfplumber_page_text(page: Any) -> str:
    """Text and tables top to bottom. Each table becomes `| a | b |` rows in its place."""
    tables = sorted(page.find_tables(), key=lambda t: t.bbox[1])
    parts: list[str] = []
    top = page.bbox[1]
    x0, x1, bottom = page.bbox[0], page.bbox[2], page.bbox[3]

    def text_between(y0: float, y1: float) -> None:
        if y1 - y0 > 0.5:
            text = page.crop((x0, y0, x1, y1), strict=False).extract_text() or ""
            if text.strip():
                parts.append(text)

    for table in tables:
        t_top, t_bottom = max(table.bbox[1], top), table.bbox[3]
        text_between(top, t_top)
        cells = table.extract()
        rows = [table_line([c or "" for c in row]) for row in cells]
        if rows:
            # Header separator, so the table is markdown like pymupdf4llm's output.
            rows.insert(1, table_line(["---"] * len(cells[0])))
            parts.append("\n".join(rows))
        top = max(top, t_bottom)
    text_between(top, bottom)
    return "\n\n".join(parts)


def _pdfplumber_hidden(page: Any, page_no: int, mode: str,
                       backdrops: Any) -> tuple[Any, list[Hidden]]:
    """The page with glyphs no one can see filtered out (`drop`), and what was found."""
    from .pdf_paint import SEE_THROUGH, Covers, Trace, glyph_key, near, rgb, trace

    how = trace(page) or Trace()
    covers = Covers(how.covers)
    images = [(i["x0"], i["top"], i["x1"], i["bottom"]) for i in page.images]
    painted = list(images) + [
        (s["x0"], s["top"], s["x1"], s["bottom"]) for s in (*page.rects, *page.curves)
        if s.get("fill") and not is_white(s.get("non_stroking_color"))]
    # What a viewer shows is the crop box; pdfplumber reads the whole media box.
    crop = page.cropbox
    shown = (max(crop[0], page.bbox[0]), max(crop[1], page.bbox[1]),
             min(crop[2], page.bbox[2]), min(crop[3], page.bbox[3]))
    width, height = shown[2] - shown[0], shown[3] - shown[1]
    ocr_layer = is_ocr_layer(images, shown)

    keys: list[tuple[str, float, float]] = []
    glyphs: list[Glyph] = []
    for c in page.chars:
        if c["text"].isspace():
            continue
        key = glyph_key(c["text"], c["x0"] - page.mediabox[0], c["y0"])
        # Equal glyphs at one spot come in the order they were painted, here and in the trace.
        drawn = how.glyphs[key].pop(0) if how.glyphs.get(key) else None
        fill, outline = c.get("non_stroking_color"), c.get("stroking_color")
        colors: tuple[Any, ...] = (fill,)
        invisible, covered, same = False, None, None
        if drawn is not None:
            invisible = (drawn.mode in (3, 7) or drawn.alpha <= SEE_THROUGH
                         or drawn.string in how.clipped)
            colors = {1: (outline,), 5: (outline,), 2: (fill, outline),
                      6: (fill, outline)}.get(drawn.mode, (fill,))
            color = rgb(fill) if len(colors) == 1 and colors[0] is fill else None
            for cover in covers.at(drawn.box):
                if cover.order > drawn.order:
                    covered = "box" if covered == "box" or not cover.image else "image"
                elif color is not None and cover.color is not None and near(cover.color, color):
                    same = color
        keys.append(glyph_key(c["text"], c["x0"], c["y0"]))
        glyphs.append(Glyph((c["x0"] - shown[0], c["top"] - shown[1],
                             c["x1"] - shown[0], c["bottom"] - shown[1]),
                            c.get("size"), colors, invisible, covered, same, c["text"]))
    reasons = glyph_reasons(
        glyphs, (0, 0, width, height),
        [(p[0] - shown[0], p[1] - shown[1], p[2] - shown[0], p[3] - shown[1]) for p in painted],
        ocr_layer, lambda: backdrops.page(page_no - 1, width, height))
    doomed = {key for key, reason in zip(keys, reasons, strict=True) if reason is not None}
    if mode == "drop" and doomed:
        # The same glyph drawn again on top, where it can be seen, stays.
        doomed -= {key for key, reason in zip(keys, reasons, strict=True) if reason is None}
        page = page.filter(lambda o: o.get("object_type") != "char"
                           or glyph_key(o["text"], o["x0"], o["y0"]) not in doomed)
    return page, tally(page_no, [reason for reason in reasons if reason])


def _load_pdf_pdfplumber(path: str, password: str | None, hidden: str = "keep") -> list[Page]:
    import pdfplumber

    try:
        pdf = pdfplumber.open(path, password=password or "")
    except Exception as exc:
        if _wrong_password(exc):
            raise UnsupportedFormat("encrypted PDF: set QAECHI_PDF_PASSWORD") from None
        raise
    from .pdf_paint import PdfiumBackdrops

    pages: list[Page] = []
    found: list[Hidden] = []
    backdrops = PdfiumBackdrops(path, password)
    with pdf:
        try:
            for i, page in enumerate(pdf.pages, start=1):
                if hidden != "keep":
                    page, seen = _pdfplumber_hidden(page, i, hidden, backdrops)
                    found.extend(seen)
                pages.append(Page(page_no=i, text=_pdfplumber_page_text(page), kind="pdf"))
        finally:
            backdrops.close()
    attach(pages, found)
    return pages


def load_pdf(path: str, password: str | None = None, engine: str = "auto",
             hidden: str = "keep") -> list[Page]:
    use = pdf_engine(engine)
    # Neither MuPDF nor pdfminer is safe to share across threads, and jobs run in a pool.
    with PDF_LOCK:
        if use == "pymupdf":
            return _load_pdf_pymupdf(path, password, hidden)
        return _load_pdf_pdfplumber(path, password, hidden)


# --- PPTX -----------------------------------------------------------------------------

def _one_line(text: str) -> str:
    # A line break inside a cell would split one table row into two lines.
    return " ".join(text.split())


def table_line(cells: list[str]) -> str:
    return "| " + " | ".join(_one_line(c) for c in cells) + " |"


def _reading_order(shapes: Any) -> list[Any]:
    # Shapes are stored in z-order (creation order), not reading order.
    far = 1 << 62

    def key(shape: Any) -> tuple[int, int]:
        top, left = getattr(shape, "top", None), getattr(shape, "left", None)
        return (far if top is None else top, far if left is None else left)

    return sorted(shapes, key=key)


def _chart_lines(chart: Any) -> list[str]:
    if not len(chart.plots):
        return []
    plot = chart.plots[0]
    title = _one_line(chart.chart_title.text_frame.text) if chart.has_title else ""
    lines = [f"[chart: {title}]" if title else "[chart]",
             table_line(["series", *(str(c) for c in plot.categories)])]
    for series in plot.series:
        lines.append(table_line([series.name or "", *(format_cell(v) for v in series.values)]))
    return lines


@dataclass
class _SlideCheck:
    """Hidden-text rules for one slide: off-slide shapes and runs under 1 pt."""
    width: int | None
    height: int | None
    mode: str = "keep"
    reasons: list[str] = field(default_factory=list)

    def off_slide(self, shape: Any) -> bool:
        left, top = getattr(shape, "left", None), getattr(shape, "top", None)
        w, h = getattr(shape, "width", None), getattr(shape, "height", None)
        if None in (left, top, w, h, self.width, self.height):
            return False
        return (left + w <= 0 or top + h <= 0
                or left >= self.width or top >= self.height)  # type: ignore[operator]

    def text(self, frame: Any) -> str:
        if self.mode == "keep":
            return frame.text
        from pptx.oxml.ns import qn

        lines, tiny = [], False
        for para in frame.paragraphs:
            kept = []
            for run in para.runs:
                # The raw attribute: PowerPoint never writes under 1 pt (sz 100), so only a
                # crafted file has it, and python-pptx's own reader raises on such a value.
                rpr = run._r.find(qn("a:rPr"))
                size = rpr.get("sz", "") if rpr is not None else ""
                if size.isdigit() and 0 < int(size) < 100:
                    tiny = True
                    self.reasons.extend(["tiny"] * len("".join(run.text.split())))
                    if self.mode == "drop":
                        continue
                kept.append(run.text)
            lines.append("".join(kept))
        return "\n".join(lines) if tiny and self.mode == "drop" else frame.text


def _shape_lines(shape: Any, title_id: int | None, check: _SlideCheck | None = None,
                 top_level: bool = True) -> list[str]:
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    check = check or _SlideCheck(None, None)
    if top_level and check.mode != "keep" and check.off_slide(shape):
        lines = _shape_lines(shape, title_id, _SlideCheck(None, None), top_level=False)
        check.reasons.extend(["off_page"] * len("".join("".join(lines).split())))
        if check.mode == "drop":
            return []
        return lines
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        out: list[str] = []
        for child in _reading_order(shape.shapes):
            # Children are placed in the group's own coordinates, not the slide's.
            out.extend(_shape_lines(child, title_id, check, top_level=False))
        return out
    if getattr(shape, "has_table", False):
        return [table_line([c.text for c in row.cells]) for row in shape.table.rows]
    if getattr(shape, "has_chart", False):
        return _chart_lines(shape.chart)
    if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
        if shape.shape_id == title_id:
            return []  # already written as the heading
        text = check.text(shape.text_frame)
        return [text] if text.strip() else []
    return []


def load_pptx(path: str, hidden: str = "keep") -> list[Page]:
    """Slides in order. With `hidden` other than keep: shapes entirely off the slide and runs
    under 1 pt are left out (`drop`) or recorded (`report`). A slide hidden from the slide
    show is still read, like a hidden sheet, and marked `[hidden slide]`."""
    from . import zipguard

    # Before the library import: the size limit needs only zipfile, so it holds without the extra.
    zipguard.check(path, ".pptx")
    from pptx import Presentation

    deck = Presentation(path)
    pages: list[Page] = []
    found: list[Hidden] = []
    for i, slide in enumerate(deck.slides, start=1):
        check = _SlideCheck(deck.slide_width, deck.slide_height, hidden)
        parts: list[str] = []
        if hidden != "keep" and slide._element.get("show") in ("0", "false"):
            parts.append("[hidden slide]")
        title = slide.shapes.title
        title_id = None
        if title is not None and title.text_frame.text.strip():
            title_id = title.shape_id
            parts.append(f"# {_one_line(title.text_frame.text)}")
        for shape in _reading_order(slide.shapes):
            parts.extend(_shape_lines(shape, title_id, check))
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append(f"[notes]\n{notes}")
        pages.append(Page(page_no=i, text="\n".join(p for p in parts if p), kind="slide"))
        found.extend(tally(i, check.reasons))
    attach(pages, found)
    return pages


# --- XLSX / CSV -----------------------------------------------------------------------

def load_xlsx_sheets(path: str, max_rows: int = MAX_SHEET_ROWS) -> list[SheetRows]:
    """Read every sheet. The active sheet is just whichever one was open on save."""
    from . import zipguard

    # Before the library import: the size limit needs only zipfile, so it holds without the extra.
    zipguard.check(path, ".xlsx")
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        out: list[SheetRows] = []
        for i, name in enumerate(wb.sheetnames, start=1):
            ws = wb[name]
            rows: list[list[object]] = []
            truncated = False
            for row in ws.iter_rows(values_only=True):
                if len(rows) >= max_rows:
                    truncated = True
                    break
                rows.append(list(row))
            hidden = getattr(ws, "sheet_state", "visible") != "visible"
            out.append(SheetRows(index=i, name=name, rows=rows, truncated=truncated,
                                 hidden=hidden))
        return out
    finally:
        wb.close()


def load_csv_rows(path: str, max_rows: int = MAX_SHEET_ROWS) -> SheetRows:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows: list[list[object]] = []
        truncated = False
        for row in csv.reader(fh, dialect):
            if len(rows) >= max_rows:
                truncated = True
                break
            rows.append(list(row))
    return SheetRows(index=1, name=Path(path).name, rows=rows, truncated=truncated)


def format_cell(value: object) -> str:
    """A cell as it reads on screen. Nothing is rounded: only a `.0` or a `00:00:00`
    that the cell never showed is dropped."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).upper()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, dt.datetime) and value.time() == dt.time(0):
        return value.date().isoformat()
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    return _one_line(str(value))


def row_text(row: list[object]) -> str:
    """One row as text. Parsers quote rows in this same form, so quotes match the pages.

    Trailing empty cells are dropped; empty cells in the middle stay so columns line up.
    """
    cells = [format_cell(c) for c in row]
    while cells and not cells[-1]:
        cells.pop()
    return " | ".join(cells)


def sheet_pages(sheets: list[SheetRows], max_rows: int = MAX_SHEET_TEXT_ROWS) -> list[Page]:
    pages: list[Page] = []
    for sheet in sheets:
        lines = [t for t in (row_text(r) for r in sheet.rows) if t.strip(" |")]
        # Say in the text that this is a sample, so no reader mistakes it for the whole table.
        head = f"[sheet {sheet.index}/{len(sheets)}: {sheet.name}"
        if sheet.hidden:
            head += " (hidden)"
        head += f", {len(lines):,} rows"
        if sheet.truncated:
            head += f", file has more (read up to {MAX_SHEET_ROWS:,})"
        if len(lines) > max_rows:
            head += f", first {max_rows:,} shown"
        head += "]"
        body = "\n".join(lines[:max_rows])
        pages.append(Page(page_no=sheet.index, text=f"{head}\n{body}", kind="sheet"))
    return pages


def load_html(path: str, main: str = "auto", hidden: str = "keep") -> list[Page]:
    from .html import parse_html, read_html_file

    doc = parse_html(read_html_file(path), main, hidden)
    pages = [Page(page_no=i, text=text, kind="html", locator=locator)
             for i, (locator, text) in enumerate(doc.sections, start=1)]
    if doc.notes:
        pages[0].meta["notes"] = doc.notes
    if doc.structured:
        pages[0].meta["structuredData"] = doc.structured
    attach(pages, doc.hidden)
    return pages


def load_docx(path: str, hidden: str = "keep") -> list[Page]:
    """Word to HTML (mammoth), then the HTML rules. Heading styles become h1..h6.

    Headers, footers and comments are not read; a note says so when the file has them.
    A section's locator is kept only when it is a Word bookmark (`#_Toc...`), since a CSS
    path into the converted HTML points nowhere in the .docx. Hidden runs are found (and,
    with `drop`, taken out) before mammoth reads the file (docx_hidden.py).
    """
    import io
    import zipfile

    import mammoth

    from . import zipguard
    from .docx_hidden import strip_hidden
    from .html import parse_html

    def no_image_data(image: Any) -> dict[str, str]:
        return {"src": ""}  # keep alt text, drop the base64 payload

    zipguard.check(path, ".docx")
    try:
        stripped, found = strip_hidden(path, hidden) if hidden != "keep" else (None, [])
        with open(path, "rb") as fh:
            source = io.BytesIO(stripped) if stripped is not None else fh
            converted = mammoth.convert_to_html(
                source, convert_image=mammoth.images.img_element(no_image_data))
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
    except (zipfile.BadZipFile, KeyError) as exc:
        raise UnsupportedFormat(f"not a readable .docx file: {exc}") from None
    doc = parse_html(converted.value, "off")
    pages = [Page(page_no=i, text=text, kind="html",
                  locator=locator if locator and locator.startswith("#") else None)
             for i, (locator, text) in enumerate(doc.sections, start=1)]
    skipped = [label for label, prefix in (("headers", "word/header"), ("footers", "word/footer"),
                                           ("comments", "word/comments"))
               if any(n.startswith(prefix) for n in names)]
    if skipped:
        pages[0].meta["notes"] = [f"docx: {', '.join(skipped)} not read"]
    attach(pages, found)
    return pages


def load_hwpx(path: str, hidden: str = "keep") -> list[Page]:
    """HWPX to HTML (hwpx.py), then the HTML rules. Outline levels 1-2, sections and page
    breaks start a new page. No locator: a CSS path into the converted HTML points nowhere
    in the .hwpx file."""
    from .html import parse_html
    from .hwpx import read_hwpx

    doc = read_hwpx(path, hidden)
    texts = [text for part in doc.parts for _, text in parse_html(part, "off").sections]
    texts = [t for t in texts if t.strip()] or [""]
    pages = [Page(page_no=i, text=text, kind="html") for i, text in enumerate(texts, start=1)]
    if doc.notes:
        pages[0].meta["notes"] = doc.notes
    attach(pages, doc.hidden)
    return pages


def loader_meta(pages: list[Page]) -> dict[str, Any]:
    """What the loader found about the whole document (notes, structured data)."""
    return pages[0].meta if pages else {}


def load(path: str, password: str | None = None, pdf_engine: str = "auto",
         html_main: str = "auto", ocr: OcrSettings | None = None,
         hidden: str = "keep") -> list[Page]:
    """Pages of a file. With `ocr` (OcrSettings.from_config()), scanned PDF pages and image
    files are read by OCR; without it they stay empty or are refused, as before.

    `hidden` is QAECHI_HIDDEN_TEXT (hidden.py): `drop` leaves text no one can see out of
    the pages, `report` only records it on page 1's meta, `keep` does not look."""
    from .ocr import is_image

    lower = path.lower()
    if lower.endswith((".html", ".htm", ".xhtml", ".mhtml", ".mht")):
        return load_html(path, html_main, hidden)
    if lower.endswith(".pdf"):
        pages = load_pdf(path, password, pdf_engine, hidden)
        if ocr is not None and empty_pages(pages):
            from .ocr import ocr_pdf_pages

            ocr_pdf_pages(path, pages, ocr, password)
        return pages
    if is_image(path):
        if ocr is None:
            raise UnsupportedFormat(f"{Path(path).suffix} images need OCR: set "
                                    "QAECHI_OCR=tesseract (the `ocr` extra and Tesseract)")
        from .ocr import load_image

        return load_image(path, ocr)
    if lower.endswith(".pptx"):
        return load_pptx(path, hidden)
    if lower.endswith(".docx"):
        return load_docx(path, hidden)
    if lower.endswith(".hwpx"):
        return load_hwpx(path, hidden)
    if lower.endswith(".hwp"):
        raise UnsupportedFormat("HWP 5.0 binary files are not supported: "
                                "save the file as HWPX (.hwpx) in Hancom Office")
    if lower.endswith((".xlsx", ".xlsm")):
        return sheet_pages(load_xlsx_sheets(path))
    if lower.endswith(".csv"):
        return sheet_pages([load_csv_rows(path)])
    if lower.endswith((".txt", ".md")):
        return [Page(page_no=1, text=Path(path).read_text(encoding="utf-8-sig"))]
    raise UnsupportedFormat(f"unsupported format: {Path(path).suffix or path}")
