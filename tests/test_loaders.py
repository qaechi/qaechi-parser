import datetime as dt

import pytest

from qaechi.parser.pipeline.chunk import chunk_pages, split_page
from qaechi.parser.pipeline.load import (
    Page,
    SheetRows,
    empty_pages,
    format_cell,
    load,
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
    from test_pipeline import FakeChat

    from qaechi.parser import config, llm, parse
    from qaechi.parser.pipeline import nodes

    assert empty_pages([Page(1, "x"), Page(2, "  \n"), Page(3, "y")]) == [2]

    path = tmp_path / "scan.txt"
    path.write_text("Party: Acme", encoding="utf-8")
    monkeypatch.setattr(nodes, "load", lambda p, pw: [Page(1, "Party: Acme"), Page(2, "")])
    monkeypatch.setattr(config, "llm_available", lambda: True)
    monkeypatch.setattr(llm, "chat_model", lambda: FakeChat({
        "party": {"value": "Acme", "quote": "Party: Acme", "confidence": 0.9}}))
    result = parse(str(path), "contract", fields=[{"name": "party"}])
    assert any("no text on 1 page(s): 2" in n for n in result.notes)
