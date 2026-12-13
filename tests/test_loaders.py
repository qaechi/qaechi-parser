# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import datetime as dt

import pytest

from qaechi.parser.pipeline.chunk import chunk_pages, split_page
from qaechi.parser.pipeline.load import (
    Page,
    SheetRows,
    empty_pages,
    format_cell,
    load,
    load_pdf,
    pdf_engine,
    row_text,
    sheet_pages,
)
from qaechi.parser.pipeline.verbatim import find_chunk

# --- PPTX ------------------------------------------------------------------------------

@pytest.fixture
def deck(tmp_path):
    pptx = pytest.importorskip("pptx")
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])  # title only
    slide.shapes.title.text = "Q3 review"
    # Added bottom first: z-order is not reading order.
    slide.shapes.add_textbox(Inches(1), Inches(6), Inches(4), Inches(1)).text_frame.text = "bottom"
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1)).text_frame.text = "top"
    group = slide.shapes.add_group_shape()
    group.shapes.add_textbox(Inches(5), Inches(3), Inches(2), Inches(1)).text_frame.text = (
        "inside group")
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(4), Inches(4), Inches(1)).table
    for r, row in enumerate([["Item", "Amount"], ["Hosting", "30,000"]]):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    data = CategoryChartData()
    data.categories = ["Jan", "Feb"]
    data.add_series("Revenue", (10.0, 12.5))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(5), Inches(5),
                           Inches(3), Inches(2), data)
    slide.notes_slide.notes_text_frame.text = "speaker note"
    path = tmp_path / "deck.pptx"
    prs.save(path)
    return path


def test_pptx_reads_everything_in_reading_order(deck):
    [page] = load(str(deck))
    lines = page.text.splitlines()
    assert page.kind == "slide"
    assert lines[0] == "# Q3 review"
    assert lines.count("# Q3 review") == 1  # the title is not repeated
    assert lines.index("top") < lines.index("inside group") < lines.index("bottom")
    assert "| Hosting | 30,000 |" in lines
    assert "| series | Jan | Feb |" in lines and "| Revenue | 10 | 12.5 |" in lines
    assert lines[-2:] == ["[notes]", "speaker note"]


# --- XLSX ------------------------------------------------------------------------------

def test_row_text_trims_trailing_cells_but_keeps_columns():
    assert row_text(["a", None, "b", None, None]) == "a |  | b"
    assert row_text([None, None]) == ""
    assert row_text(["two\nlines", 3.0]) == "two lines | 3"


@pytest.mark.parametrize("raw, expected", [
    (1200000.0, "1200000"), (0.1, "0.1"), (True, "TRUE"),
    (dt.datetime(2026, 1, 31), "2026-01-31"), (dt.datetime(2026, 1, 31, 9, 30), "2026-01-31T09:30:00"),
    (dt.date(2026, 2, 1), "2026-02-01"),
])
def test_format_cell(raw, expected):
    assert format_cell(raw) == expected


def test_sheet_pages_skip_blank_rows_and_mark_hidden():
    sheet = SheetRows(index=1, name="Data", rows=[["a", 1, None, None], [None] * 4, ["b", 2]],
                      truncated=False, hidden=True)
    [page] = sheet_pages([sheet])
    assert page.kind == "sheet"
    assert page.text == "[sheet 1/1: Data (hidden), 2 rows]\na | 1\nb | 2"


def test_xlsx_reads_hidden_sheets(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    wb.active.append(["visible"])
    hidden = wb.create_sheet("Backup")
    hidden.append(["secret total", 99])
    hidden.sheet_state = "hidden"
    path = tmp_path / "book.xlsx"
    wb.save(path)
    pages = load(str(path))
    assert "(hidden)" in pages[1].text and "secret total | 99" in pages[1].text


# --- PDF -------------------------------------------------------------------------------

def _pdf(content: str) -> bytes:
    """A one-page PDF with Helvetica, written by hand so tests need no PDF writer."""
    stream = content.encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1, xref)
    return bytes(out)


def _text(x: int, y: int, s: str) -> str:
    return f"BT /F1 12 Tf {x} {y} Td ({s}) Tj ET\n"


INVOICE = (_text(72, 740, "Invoice 2026-001")
           # A 2x2 ruled table between the heading and the total.
           + "72 600 300 60 re S 72 630 m 372 630 l S 222 600 m 222 660 l S\n"
           + _text(80, 640, "Item") + _text(230, 640, "Amount")
           + _text(80, 610, "Hosting") + _text(230, 610, "30,000")
           + _text(72, 560, "Total due 30,000"))


def test_pdfplumber_keeps_table_rows_in_reading_order(tmp_path):
    pytest.importorskip("pdfplumber")
    path = tmp_path / "invoice.pdf"
    path.write_bytes(_pdf(INVOICE))
    [page] = load_pdf(str(path), engine="pdfplumber")
    assert page.page_no == 1 and page.kind == "pdf"
    text = page.text
    assert "| Item | Amount |" in text and "| Hosting | 30,000 |" in text
    assert text.index("Invoice 2026-001") < text.index("| Item |") < text.index("Total due")
    # Cell text appears once, in the table, not again as loose prose.
    assert text.count("Hosting") == 1


def test_pdfplumber_keeps_a_page_with_no_text(tmp_path):
    pytest.importorskip("pdfplumber")
    path = tmp_path / "scan.pdf"
    path.write_bytes(_pdf("72 600 300 60 re S\n"))
    assert empty_pages(load_pdf(str(path), engine="pdfplumber")) == [1]


@pytest.mark.parametrize("engine", ["pdfplumber", "pymupdf"])
def test_encrypted_pdf_needs_the_password(tmp_path, engine):
    pymupdf = pytest.importorskip("pymupdf")  # writes the encrypted file
    pytest.importorskip("pdfplumber" if engine == "pdfplumber" else "pymupdf4llm")
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Secret clause")
    path = tmp_path / "locked.pdf"
    doc.save(str(path), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="own")
    doc.close()
    with pytest.raises(ValueError, match="QAECHI_PDF_PASSWORD"):
        load_pdf(str(path), engine=engine)
    with pytest.raises(ValueError, match="QAECHI_PDF_PASSWORD"):
        load_pdf(str(path), password="wrong", engine=engine)
    assert "Secret clause" in load_pdf(str(path), password="pw", engine=engine)[0].text


def test_pdf_engine_choice(monkeypatch):
    from qaechi.parser.pipeline import load as load_mod

    installed = {"pdfplumber"}
    monkeypatch.setattr(load_mod, "_installed", lambda m: m in installed)
    assert pdf_engine("auto") == "pdfplumber"
    with pytest.raises(ImportError, match=r"qaechi-parser\[pymupdf\]"):
        pdf_engine("pymupdf")
    with pytest.raises(ValueError, match="unknown PDF engine"):
        pdf_engine("mupdf")

    # An install that already has PyMuPDF keeps it under auto, so its output does not change.
    installed |= {"pymupdf", "pymupdf4llm"}
    assert pdf_engine("auto") == "pymupdf"
    assert pdf_engine("pdfplumber") == "pdfplumber"

    installed.clear()
    with pytest.raises(ImportError, match=r"qaechi-parser\[parse\]"):
        pdf_engine("auto")


def test_pdf_engine_setting(monkeypatch):
    from qaechi.parser import config

    monkeypatch.delenv("QAECHI_PDF_ENGINE", raising=False)
    assert config.pdf_engine() == "auto"
    monkeypatch.setenv("QAECHI_PDF_ENGINE", " PDFPlumber ")
    assert config.pdf_engine() == "pdfplumber"
    monkeypatch.setenv("QAECHI_PDF_ENGINE", "typo")
    assert config.pdf_engine() == "auto"


# --- chunking --------------------------------------------------------------------------

def test_mixed_page_splits_prose_but_not_the_table():
    table = "\n".join(["| Item | Amount |", "|---|---|"] + [f"| row {i} | {i},000 |"
                                                         for i in range(60)])
    text = ("intro sentence. " * 120) + "\n" + table + "\n" + ("closing words. " * 120)
    parts = split_page(Page(1, text, kind="pdf"))
    holding = [p for p in parts if "| row 0 |" in p]
    assert len(parts) > 2
    assert len(holding) == 1 and "| row 59 |" in holding[0] and "| Item | Amount |" in holding[0]


def test_sheet_page_is_one_chunk_even_when_long():
    text = "\n".join(f"label {i} | {i}" for i in range(500))
    assert len(chunk_pages([Page(2, text, kind="sheet")], "ledger", None)) == 1


def test_short_page_is_one_chunk():
    assert split_page(Page(1, "Intro\n| a | b |\nOutro")) == ["Intro\n| a | b |\nOutro"]


# --- verbatim --------------------------------------------------------------------------

@pytest.mark.parametrize("source, quote", [
    ("| **Fee** | 1,000 |", "Fee 1,000"),
    ("Fee 1,000", "Fee 1,000"),
    ("Fee １,０００", "Fee 1,000"),
    ("Term: 2026–2027", "Term: 2026-2027"),
    ("He said “yes”", 'He said "yes"'),
    ("line one<br>line two", "line one line two"),
])
def test_quote_match_tolerates_formatting(source, quote):
    assert find_chunk(quote, chunk_pages([Page(1, source)], "x", None)) is not None


@pytest.mark.parametrize("quote", ["Fee 1,001", "Fee 10,00", "Fee -1,000", "fee 1,000"])
def test_quote_match_rejects_changed_content(quote):
    assert find_chunk(quote, chunk_pages([Page(1, "| **Fee** | 1,000 |")], "x", None)) is None


# --- empty pages -----------------------------------------------------------------------

def test_empty_pages_are_reported(monkeypatch, tmp_path):
    from test_pipeline import FakeProvider

    from qaechi.parser import config, llm, parse
    from qaechi.parser.pipeline import nodes

    assert empty_pages([Page(1, "x"), Page(2, "  \n"), Page(3, "y")]) == [2]

    path = tmp_path / "scan.txt"
    path.write_text("Party: Acme", encoding="utf-8")
    monkeypatch.setattr(nodes, "load", lambda p, *_: [Page(1, "Party: Acme"), Page(2, "")])
    monkeypatch.setattr(config, "llm_available", lambda role="extract": True)
    monkeypatch.setattr(llm, "provider", lambda role="extract": FakeProvider({
        "party": {"value": "Acme", "quote": "Party: Acme", "confidence": 0.9}}))
    result = parse(str(path), "contract", fields=[{"name": "party"}])
    assert any("no text on 1 page(s): 2" in n for n in result.notes)
