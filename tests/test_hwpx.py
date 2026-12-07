# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import zipfile

import pytest

pytest.importorskip("lxml")

from qaechi.parser.errors import UnsupportedFormat  # noqa: E402
from qaechi.parser.pipeline import hwpx  # noqa: E402
from qaechi.parser.pipeline.chunk import chunk_pages  # noqa: E402
from qaechi.parser.pipeline.load import load  # noqa: E402
from qaechi.parser.pipeline.verbatim import find_chunk  # noqa: E402

NS = ('xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
      'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
      'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"')

# paraPr 0: body text, 1: outline level 1 (개요 1), 2: outline level 2, 3: level 3.
HEADER = f"""<?xml version="1.0" encoding="UTF-8"?>
<hh:head {NS}><hh:refList><hh:paraProperties>
<hh:paraPr id="0"><hh:heading type="NONE" idRef="0" level="0"/></hh:paraPr>
<hh:paraPr id="1"><hh:heading type="OUTLINE" idRef="0" level="0"/></hh:paraPr>
<hh:paraPr id="2"><hh:heading type="OUTLINE" idRef="0" level="1"/></hh:paraPr>
<hh:paraPr id="3"><hh:heading type="OUTLINE" idRef="0" level="2"/></hh:paraPr>
<hh:paraPr id="4"><hh:heading type="NUMBER" idRef="1" level="0"/></hh:paraPr>
</hh:paraProperties></hh:refList></hh:head>"""


def p(body: str, para: int = 0, page_break: bool = False) -> str:
    brk = ' pageBreak="1"' if page_break else ""
    return (f'<hp:p paraPrIDRef="{para}" styleIDRef="0"{brk}>'
            f'<hp:run charPrIDRef="0">{body}</hp:run></hp:p>')


def t(text: str) -> str:
    return f"<hp:t>{text}</hp:t>"


def cell(row: int, col: int, body: str, rows: int = 1, cols: int = 1) -> str:
    return (f'<hp:tc><hp:subList>{body}</hp:subList><hp:cellAddr colAddr="{col}" rowAddr="{row}"/>'
            f'<hp:cellSpan colSpan="{cols}" rowSpan="{rows}"/></hp:tc>')


def table(*rows: str) -> str:
    return "<hp:tbl>" + "".join(f"<hp:tr>{r}</hp:tr>" for r in rows) + "</hp:tbl>"


def section(*paras: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {NS}>{"".join(paras)}</hs:sec>'


def write_hwpx(path, *sections: str, header: str = HEADER, mimetype: bytes = hwpx.MIMETYPE,
               extra: dict[str, bytes] | None = None, spine: list[int] | None = None):
    order = spine if spine is not None else list(range(len(sections)))
    hpf = ('<?xml version="1.0" encoding="UTF-8"?><opf:package '
           'xmlns:opf="http://www.idpf.org/2007/opf/"><opf:manifest>'
           + "".join(f'<opf:item id="section{i}" href="Contents/section{i}.xml" '
                     'media-type="application/xml"/>' for i in range(len(sections)))
           + "</opf:manifest><opf:spine>"
           + "".join(f'<opf:itemref idref="section{i}"/>' for i in order)
           + "</opf:spine></opf:package>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), mimetype)  # stored, first, as Hancom does
        zf.writestr("Contents/content.hpf", hpf)
        zf.writestr("Contents/header.xml", header)
        for i, sec in enumerate(sections):
            zf.writestr(f"Contents/section{i}.xml", sec)
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return path


@pytest.fixture
def report(tmp_path):
    return write_hwpx(
        tmp_path / "report.hwpx",
        section(
            p(t("2026년 사업 보고서")),
            p(t("제1장 개요"), para=1),
            p(t("매출은 <hp:tab/>12,500,000원이다.")
              + t("둘째 줄<hp:lineBreak/>셋째 줄")),
            p(table(cell(0, 0, p(t("항목"))) + cell(0, 1, p(t("금액"))),
                    cell(1, 0, p(t("설계"))) + cell(1, 1, p(t("5,000,000"))),
                    cell(2, 0, p(t("개발"))) + cell(2, 1, p(t("7,500,000"))))),
            p(t("1.1 범위"), para=3),
            p(t("번호 문단"), para=4),
            p(t("제2장 실적"), para=2),
            p(t("쪽 나눔 뒤 본문"), page_break=True),
        ),
        section(p(t("둘째 구역"))),
    )


def test_hwpx_reads_headings_tables_and_page_breaks(report):
    pages = load(str(report))
    assert [p.kind for p in pages] == ["html"] * 5
    assert pages[0].text == "2026년 사업 보고서"
    first = pages[1].text.splitlines()
    assert first[0] == "# 제1장 개요"
    assert first[1].split() == ["매출은", "12,500,000원이다.둘째", "줄"]
    assert first[2] == "셋째 줄"
    assert first[3:7] == ["| 항목 | 금액 |", "| --- | --- |", "| 설계 | 5,000,000 |",
                          "| 개발 | 7,500,000 |"]
    # Outline level 3 is a heading but no new page; a numbered paragraph is plain text.
    assert first[7:] == ["### 1.1 범위", "번호 문단"]
    assert pages[2].text == "## 제2장 실적"
    assert pages[3].text == "쪽 나눔 뒤 본문"  # pageBreak="1"
    assert pages[4].text == "둘째 구역"  # a new section
    assert all(p.locator is None for p in pages)
    assert "notes" not in pages[0].meta


def test_hwpx_quotes_verify(report):
    chunks = chunk_pages(load(str(report)), "report", None)
    assert find_chunk("매출은 12,500,000원이다.", chunks).page_no == 2
    assert find_chunk("| 개발 | 7,500,000 |", chunks) is not None


def test_hwpx_sections_follow_the_spine(tmp_path):
    path = write_hwpx(tmp_path / "order.hwpx", section(p(t("A"))), section(p(t("B"))),
                      spine=[1, 0])
    assert [p.text for p in load(str(path))] == ["B", "A"]


def test_hwpx_merged_cells_copy_their_value(tmp_path):
    path = write_hwpx(tmp_path / "merged.hwpx", section(p(table(
        cell(0, 0, p(t("구분")), rows=2) + cell(0, 1, p(t("금액")), cols=2),
        cell(1, 1, p(t("상반기"))) + cell(1, 2, p(t("하반기"))),
        cell(2, 0, p(t("매출"))) + cell(2, 1, p(t("10"))) + cell(2, 2, p(t("20")))))))
    [page] = load(str(path))
    assert page.text.splitlines() == ["| 구분 | 금액 | 금액 |", "| --- | --- | --- |",
                                      "| 구분 | 상반기 | 하반기 |", "| 매출 | 10 | 20 |"]


def test_hwpx_table_in_a_cell_is_read_as_text(tmp_path):
    inner = table(cell(0, 0, p(t("안쪽"))) + cell(0, 1, p(t("표"))))
    path = write_hwpx(tmp_path / "layout.hwpx", section(p(table(
        cell(0, 0, p(t("바깥 칸"))) + cell(0, 1, p(inner))))))
    [page] = load(str(path))
    lines = page.text.splitlines()
    assert "바깥 칸" in lines and "| 안쪽 | 표 |" in lines


def test_hwpx_notes_text_boxes_and_captions(tmp_path):
    foot = ('<hp:ctrl><hp:footNote number="1"><hp:subList>'
            + p(t("출처: 통계청")) + "</hp:subList></hp:footNote></hp:ctrl>")
    pic = ('<hp:pic><hp:shapeComment>그림입니다.</hp:shapeComment><hp:caption><hp:subList>'
           + p(t("그림 1. 추이")) + "</hp:subList></hp:caption></hp:pic>")
    box = ('<hp:rect><hp:drawText><hp:subList>' + p(t("글상자 내용"))
           + "</hp:subList></hp:drawText></hp:rect>")
    path = write_hwpx(tmp_path / "notes.hwpx", section(
        p(t("본문 문장") + foot), p(pic), p(box)))
    [page] = load(str(path))
    assert page.text.splitlines() == ["본문 문장", "[note: 출처: 통계청]",
                                      "그림 1. 추이", "글상자 내용"]


def test_hwpx_tracked_deletions_are_left_out(tmp_path):
    body = t('남는 글<hp:deleteBegin Id="1"/>지운 글<hp:deleteEnd Id="1"/>'
             '<hp:insertBegin Id="2"/> 넣은 글<hp:insertEnd Id="2"/>')
    path = write_hwpx(tmp_path / "track.hwpx", section(p(body)))
    [page] = load(str(path))
    assert page.text == "남는 글 넣은 글"
    assert page.meta["notes"] == ["hwpx: tracked deletions left out"]


def test_hwpx_headers_footers_and_equations_are_noted_not_read(tmp_path):
    hf = ('<hp:ctrl><hp:header><hp:subList>' + p(t("대외비 머리글"))
          + "</hp:subList></hp:header><hp:footer><hp:subList>" + p(t("바닥글"))
          + "</hp:subList></hp:footer></hp:ctrl>")
    eq = "<hp:equation><hp:script>a over b</hp:script></hp:equation>"
    path = write_hwpx(tmp_path / "hf.hwpx", section(p(hf + t("본문")), p(eq)))
    [page] = load(str(path))
    assert page.text == "본문"
    assert page.meta["notes"] == ["hwpx: headers, footers, equations not read"]


def test_hwpx_wrong_mimetype_fails_loudly(tmp_path):
    path = write_hwpx(tmp_path / "odt.hwpx", section(p(t("x"))),
                      mimetype=b"application/vnd.oasis.opendocument.text")
    with pytest.raises(UnsupportedFormat, match="mimetype"):
        load(str(path))


def test_broken_hwpx_fails_loudly(tmp_path):
    path = tmp_path / "broken.hwpx"
    path.write_bytes(b"not a zip file")
    with pytest.raises(UnsupportedFormat):
        load(str(path))


def test_hwpx_doctype_is_refused(tmp_path):
    bomb = ('<?xml version="1.0"?><!DOCTYPE hs:sec [<!ENTITY a "aaaaaaaaaa">'
            '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
            f'<hs:sec {NS}>' + p(t("&b;")) + "</hs:sec>")
    path = write_hwpx(tmp_path / "dtd.hwpx", bomb)
    with pytest.raises(UnsupportedFormat, match="DOCTYPE"):
        load(str(path))


def test_hwpx_part_size_is_limited(tmp_path, monkeypatch):
    monkeypatch.setattr(hwpx, "MAX_PART_BYTES", 1000)
    path = write_hwpx(tmp_path / "big.hwpx", section(*[p(t("가" * 100))] * 20))
    with pytest.raises(UnsupportedFormat, match="too large"):
        load(str(path))


def test_hwpx_password_protected_is_refused(tmp_path):
    manifest = (b'<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
                b'<odf:file-entry odf:full-path="Contents/section0.xml">'
                b'<odf:encryption-data/></odf:file-entry></odf:manifest>')
    path = write_hwpx(tmp_path / "locked.hwpx", section(p(t("x"))),
                      extra={"META-INF/manifest.xml": manifest})
    with pytest.raises(UnsupportedFormat, match="password"):
        load(str(path))


def test_hwp_binary_points_to_hwpx(tmp_path):
    path = tmp_path / "old.hwp"
    path.write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(UnsupportedFormat, match="HWPX"):
        load(str(path))


def test_hwpx_empty_document_is_one_empty_page(tmp_path):
    path = write_hwpx(tmp_path / "empty.hwpx", section(p("")))
    pages = load(str(path))
    assert [(p.page_no, p.text) for p in pages] == [(1, "")]
