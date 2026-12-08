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
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from ..errors import UnsupportedFormat

if TYPE_CHECKING:
    from .ocr import OcrSettings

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


def _load_pdf_pymupdf(path: str, password: str | None) -> list[Page]:
    import pymupdf4llm

    doc = open_pdf(path, password)
    try:
        # page_chunks keeps page boundaries, which provenance.page depends on.
        raw = pymupdf4llm.to_markdown(doc=doc, page_chunks=True, force_text=True)
    finally:
        doc.close()
    return [Page(page_no=i, text=p.get("text", ""), kind="pdf")
            for i, p in enumerate(raw, start=1)]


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


def _load_pdf_pdfplumber(path: str, password: str | None) -> list[Page]:
    import pdfplumber

    try:
        pdf = pdfplumber.open(path, password=password or "")
    except Exception as exc:
        if _wrong_password(exc):
            raise UnsupportedFormat("encrypted PDF: set QAECHI_PDF_PASSWORD") from None
        raise
    with pdf:
        return [Page(page_no=i, text=_pdfplumber_page_text(page), kind="pdf")
                for i, page in enumerate(pdf.pages, start=1)]


def load_pdf(path: str, password: str | None = None, engine: str = "auto") -> list[Page]:
    use = pdf_engine(engine)
    # Neither MuPDF nor pdfminer is safe to share across threads, and jobs run in a pool.
    with PDF_LOCK:
        if use == "pymupdf":
            return _load_pdf_pymupdf(path, password)
        return _load_pdf_pdfplumber(path, password)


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


def _shape_lines(shape: Any, title_id: int | None) -> list[str]:
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        out: list[str] = []
        for child in _reading_order(shape.shapes):
            out.extend(_shape_lines(child, title_id))
        return out
    if getattr(shape, "has_table", False):
        return [table_line([c.text for c in row.cells]) for row in shape.table.rows]
    if getattr(shape, "has_chart", False):
        return _chart_lines(shape.chart)
    if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
        if shape.shape_id == title_id:
            return []  # already written as the heading
        return [shape.text_frame.text]
    return []


def load_pptx(path: str) -> list[Page]:
    from pptx import Presentation

    pages: list[Page] = []
    for i, slide in enumerate(Presentation(path).slides, start=1):
        parts: list[str] = []
        title = slide.shapes.title
        title_id = None
        if title is not None and title.text_frame.text.strip():
            title_id = title.shape_id
            parts.append(f"# {_one_line(title.text_frame.text)}")
        for shape in _reading_order(slide.shapes):
            parts.extend(_shape_lines(shape, title_id))
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append(f"[notes]\n{notes}")
        pages.append(Page(page_no=i, text="\n".join(p for p in parts if p), kind="slide"))
    return pages


# --- XLSX / CSV -----------------------------------------------------------------------

def load_xlsx_sheets(path: str, max_rows: int = MAX_SHEET_ROWS) -> list[SheetRows]:
    """Read every sheet. The active sheet is just whichever one was open on save."""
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


def load_html(path: str, main: str = "auto") -> list[Page]:
    from .html import parse_html, read_html_file

    doc = parse_html(read_html_file(path), main)
    pages = [Page(page_no=i, text=text, kind="html", locator=locator)
             for i, (locator, text) in enumerate(doc.sections, start=1)]
    if doc.notes:
        pages[0].meta["notes"] = doc.notes
    if doc.structured:
        pages[0].meta["structuredData"] = doc.structured
    return pages


def load_docx(path: str) -> list[Page]:
    """Word to HTML (mammoth), then the HTML rules. Heading styles become h1..h6.

    Headers, footers and comments are not read; a note says so when the file has them.
    A section's locator is kept only when it is a Word bookmark (`#_Toc...`), since a CSS
    path into the converted HTML points nowhere in the .docx.
    """
    import zipfile

    import mammoth

    from .html import parse_html

    def no_image_data(image: Any) -> dict[str, str]:
        return {"src": ""}  # keep alt text, drop the base64 payload

    try:
        with open(path, "rb") as fh:
            converted = mammoth.convert_to_html(
                fh, convert_image=mammoth.images.img_element(no_image_data))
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
    return pages


def load_hwpx(path: str) -> list[Page]:
    """HWPX to HTML (hwpx.py), then the HTML rules. Outline levels 1-2, sections and page
    breaks start a new page. No locator: a CSS path into the converted HTML points nowhere
    in the .hwpx file."""
    from .html import parse_html
    from .hwpx import read_hwpx

    doc = read_hwpx(path)
    texts = [text for part in doc.parts for _, text in parse_html(part, "off").sections]
    texts = [t for t in texts if t.strip()] or [""]
    pages = [Page(page_no=i, text=text, kind="html") for i, text in enumerate(texts, start=1)]
    if doc.notes:
        pages[0].meta["notes"] = doc.notes
    return pages


def loader_meta(pages: list[Page]) -> dict[str, Any]:
    """What the loader found about the whole document (notes, structured data)."""
    return pages[0].meta if pages else {}


def load(path: str, password: str | None = None, pdf_engine: str = "auto",
         html_main: str = "auto", ocr: OcrSettings | None = None) -> list[Page]:
    """Pages of a file. With `ocr` (OcrSettings.from_config()), scanned PDF pages and image
    files are read by OCR; without it they stay empty or are refused, as before."""
    from .ocr import is_image

    lower = path.lower()
    if lower.endswith((".html", ".htm", ".xhtml", ".mhtml", ".mht")):
        return load_html(path, html_main)
    if lower.endswith(".pdf"):
        pages = load_pdf(path, password, pdf_engine)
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
        return load_pptx(path)
    if lower.endswith(".docx"):
        return load_docx(path)
    if lower.endswith(".hwpx"):
        return load_hwpx(path)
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
