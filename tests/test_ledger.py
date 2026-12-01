# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import pytest

from qaechi.parser import parse
from qaechi.parser.parsers.ledger import find_header, to_number
from qaechi.parser.registry import LayoutError


def test_reads_lines_and_total_as_written(ledger_csv):
    result = parse(str(ledger_csv), "ledger")
    assert result.route == "parser"
    assert result.parser == "ledger"
    assert [ln.label for ln in result.lines] == ["Design work", "Hosting", "Refund"]
    assert [ln.amount.value for ln in result.lines] == [1_200_000, 30_000, -5_000]
    # The total is not "fixed" to match the lines.
    assert result.total.value == 1_225_000
    assert result.groundedness == "yes"


def test_counts_skipped_rows(ledger_csv):
    result = parse(str(ledger_csv), "ledger")
    assert result.payload["sheets"][0]["skippedRows"] == 1
    assert result.payload["sheets"][0]["headerRow"] == 3


def test_quote_is_the_source_row(ledger_csv):
    line = parse(str(ledger_csv), "ledger").lines[1]
    assert line.amount.provenance.quote == "Hosting | 12 | 30000"
    assert line.amount.provenance.page == 1


def test_stops_on_unknown_layout(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(LayoutError):
        parse(str(path), "ledger")


@pytest.mark.parametrize("raw, expected", [
    ("1,000", 1000), ("₩2,500", 2500), ("(300)", -300), ("12.5", 12.5), (7.0, 7),
    ("", None), ("abc", None), (True, None),
])
def test_to_number(raw, expected):
    assert to_number(raw) == expected


def test_find_header_skips_title_rows():
    rows = [["Report"], [], ["항목", "금액"], ["a", 1]]
    assert find_header(rows) == (2, 0, 1)


def test_reads_every_xlsx_sheet(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    wb.active.title = "Cover"
    wb.active.append(["Just a cover page"])
    data = wb.create_sheet("Q1")
    data.append(["Description", "Amount"])
    data.append(["Licensing", 500])
    second = wb.create_sheet("Q2")
    second.append(["Description", "Amount"])
    second.append(["Licensing", 700])
    path = tmp_path / "book.xlsx"
    wb.save(path)

    result = parse(str(path), "ledger")
    assert [ln.amount.value for ln in result.lines] == [500, 700]
    assert [ln.amount.provenance.page for ln in result.lines] == [2, 3]
    assert result.payload["skippedSheets"] == ["Cover"]
