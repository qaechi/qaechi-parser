# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import pytest

pytest.importorskip("mammoth")
docx = pytest.importorskip("docx")  # python-docx, only to write the fixtures

from qaechi.parser.errors import UnsupportedFormat  # noqa: E402
from qaechi.parser.pipeline.chunk import chunk_pages  # noqa: E402
from qaechi.parser.pipeline.load import load  # noqa: E402
from qaechi.parser.pipeline.verbatim import find_chunk  # noqa: E402


@pytest.fixture
def contract(tmp_path):
    doc = docx.Document()
    doc.add_paragraph("용역 계약서 초안")
    doc.add_heading("제1조 계약 금액", level=1)
    p = doc.add_paragraph("계약 금액은 ")
    p.add_run("12,500,000원").bold = True
    p.add_run("(부가세 별도)으로 한다.")
    table = doc.add_table(rows=3, cols=2)
    for r, row in enumerate([["항목", "금액"], ["설계", "5,000,000"], ["개발", "7,500,000"]]):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    doc.add_heading("제2조 납품", level=1)
    doc.add_paragraph("납품 장소", style="List Bullet")
    doc.add_paragraph("검수 일정", style="List Bullet")
    doc.add_heading("2.1 검수 기준", level=3)
    doc.add_paragraph("검수는 10일 안에 마친다.")
    path = tmp_path / "contract.docx"
    doc.save(path)
    return path


def test_docx_reads_heading_sections_tables_and_lists(contract):
    pages = load(str(contract))
    assert [p.kind for p in pages] == ["html"] * 3
    assert pages[0].text == "용역 계약서 초안"
    first = pages[1].text.splitlines()
    assert first[0] == "# 제1조 계약 금액"
    assert "계약 금액은 12,500,000원(부가세 별도)으로 한다." in first
    assert first[-4:] == ["| 항목 | 금액 |", "| --- | --- |", "| 설계 | 5,000,000 |",
                          "| 개발 | 7,500,000 |"]
    assert pages[2].text.splitlines() == ["# 제2조 납품", "- 납품 장소", "- 검수 일정",
                                          "### 2.1 검수 기준", "검수는 10일 안에 마친다."]
    assert all(p.locator is None for p in pages)  # no bookmarks, and no CSS paths for Word


def test_docx_quotes_verify(contract):
    chunks = chunk_pages(load(str(contract)), "contract", None)
    assert find_chunk("계약 금액은 12,500,000원", chunks).page_no == 2
    assert find_chunk("| 개발 | 7,500,000 |", chunks) is not None


def test_docx_header_is_noted_not_read(tmp_path):
    doc = docx.Document()
    doc.sections[0].header.paragraphs[0].text = "대외비 머리글"
    doc.add_paragraph("본문")
    path = tmp_path / "header.docx"
    doc.save(path)
    [page] = load(str(path))
    assert page.text == "본문"
    assert page.meta["notes"] == ["docx: headers not read"]


def test_broken_docx_fails_loudly(tmp_path):
    path = tmp_path / "broken.docx"
    path.write_bytes(b"not a zip file")
    with pytest.raises(UnsupportedFormat):
        load(str(path))
