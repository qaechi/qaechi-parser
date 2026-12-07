# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import json
import random

import pytest

pytest.importorskip("lxml")

from qaechi.parser.pipeline import html as htmlmod  # noqa: E402
from qaechi.parser.pipeline.chunk import chunk_pages  # noqa: E402
from qaechi.parser.pipeline.load import load  # noqa: E402
from qaechi.parser.pipeline.verbatim import find_chunk  # noqa: E402


@pytest.fixture(autouse=True)
def markup_only(monkeypatch):
    # The extractor-based main block is tested on its own; the rest use the markup rules.
    monkeypatch.setattr(htmlmod, "_by_extractor", lambda body, text: None)


NOTICE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>공지</title>
<style>.x{color:red}</style><script>var t = "2026-12-07T10:00";</script>
<script type="application/ld+json">{"@type": "GovernmentService", "name": "보조금 신청"}</script>
</head><body>
<div id="header"><ul class="gnb"><li><a href="/">홈</a></li><li>알림</li></ul></div>
<nav class="breadcrumb">홈 &gt; 알림 &gt; 공지</nav>
<div id="contents">
  <h2 id="notice-title">2027년 보조금 신청 안내</h2>
  <p>신청 기간은 <b>2027-01-02</b>부터 2027-01-31까지입니다.&nbsp;늦은 신청은 받지 않습니다.</p>
  <dl class="info"><dt>담당 부서</dt><dd>지역경제과</dd><dt>전화</dt><dd>02-123-4567</dd></dl>
  <table>
    <caption>지원 금액</caption>
    <thead><tr><th>구분</th><th>대상</th><th>금액</th></tr></thead>
    <tbody>
      <tr><td rowspan="2">소상공인</td><td>일반</td><td>1,200,000</td></tr>
      <tr><td>청년</td><td>1,500,000</td></tr>
      <tr><td colspan="2">합계 한도</td><td>2,700,000</td></tr>
    </tbody>
  </table>
  <h2 id="files">첨부 파일</h2>
  <ul><li><a href="/f/1.pdf">신청서.pdf</a></li><li><a href="/f/2.hwpx">안내문.hwpx</a></li></ul>
  <img src="map.png" alt="접수처 위치">
  <p hidden>숨긴 문단</p><p style="display: none">안 보이는 문단</p>
</div>
<div id="footer">Copyright 2026 예시시청</div>
</body></html>
"""


def write(tmp_path, name, content, encoding="utf-8"):
    path = tmp_path / name
    path.write_bytes(content.encode(encoding) if isinstance(content, str) else content)
    return str(path)


def test_notice_page_sections_tables_and_lists(tmp_path):
    pages = load(write(tmp_path, "notice.html", NOTICE))
    assert [p.kind for p in pages] == ["html", "html"]
    first, second = pages
    assert first.page_no == 1 and first.locator == "#notice-title"
    assert second.page_no == 2 and second.locator == "#files"
    lines = first.text.splitlines()
    assert lines[0] == "## 2027년 보조금 신청 안내"
    assert "신청 기간은 2027-01-02부터 2027-01-31까지입니다. 늦은 신청은 받지 않습니다." in lines
    assert "담당 부서: 지역경제과" in lines and "전화: 02-123-4567" in lines
    assert "지원 금액" in lines
    table = [line for line in lines if line.startswith("|")]
    assert table == [
        "| 구분 | 대상 | 금액 |",
        "| --- | --- | --- |",
        "| 소상공인 | 일반 | 1,200,000 |",
        "| 소상공인 | 청년 | 1,500,000 |",
        "| 합계 한도 | 합계 한도 | 2,700,000 |",
    ]
    assert second.text.splitlines() == ["## 첨부 파일", "- 신청서.pdf", "- 안내문.hwpx",
                                        "[image: 접수처 위치]"]


def test_chrome_scripts_and_hidden_content_are_left_out(tmp_path):
    text = "\n".join(p.text for p in load(write(tmp_path, "notice.html", NOTICE)))
    for gone in ("홈", "알림 > 공지", "Copyright", "var t", "color:red", "숨긴", "안 보이는",
                 "/f/1.pdf", "GovernmentService"):
        assert gone not in text


def test_main_off_reads_the_whole_page(tmp_path):
    pages = load(write(tmp_path, "notice.html", NOTICE), html_main="off")
    text = "\n".join(p.text for p in pages)
    assert "Copyright 2026 예시시청" in text and "홈" in text
    assert "숨긴" not in text  # hidden content is never text


def test_json_ld_and_notes_are_kept_on_page_one(tmp_path):
    [first, _] = load(write(tmp_path, "notice.html", NOTICE))
    assert first.meta["structuredData"] == [{"@type": "GovernmentService", "name": "보조금 신청"}]
    assert "notes" not in first.meta


def test_euc_kr_page_is_decoded(tmp_path):
    page = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=euc-kr">'
            '</head><body><p>똠방각하 결재 금액 30,000원</p></body></html>')
    [only] = load(write(tmp_path, "old.htm", page, encoding="cp949"))
    assert only.text == "똠방각하 결재 금액 30,000원"


def test_undeclared_encoding_is_guessed(tmp_path):
    page = "<html><body><p>" + "공공기관 고시 본문입니다. " * 20 + "</p></body></html>"
    [only] = load(write(tmp_path, "guess.html", page, encoding="cp949"))
    assert only.text.startswith("공공기관 고시 본문입니다.")


def test_crawler_sidecar_charset_is_used(tmp_path):
    path = write(tmp_path, "snap.html", "<p>세금계산서 발행일</p>", encoding="cp949")
    (tmp_path / "snap.html.meta.json").write_text(
        json.dumps({"contentType": "text/html; charset=EUC-KR"}), encoding="utf-8")
    assert load(path)[0].text == "세금계산서 발행일"


def test_mhtml_reads_the_html_part(tmp_path):
    body = "<html><body><h1 id='t'>저장한 페이지</h1><p>본문 &amp; 표</p></body></html>"
    mhtml = ("From: <Saved by Blink>\r\nSubject: saved\r\nMIME-Version: 1.0\r\n"
             'Content-Type: multipart/related; type="text/html"; boundary="B"\r\n\r\n'
             "--B\r\nContent-Type: text/html; charset=utf-8\r\n"
             "Content-Transfer-Encoding: quoted-printable\r\n\r\n"
             + body.replace("=", "=3D") + "\r\n"
             "--B\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\n\r\n"
             "iVBORw0KGgo=\r\n--B--\r\n")
    [only] = load(write(tmp_path, "page.mhtml", mhtml))
    assert only.text.splitlines() == ["# 저장한 페이지", "본문 & 표"]
    assert only.locator == "#t"


def test_mhtml_without_html_fails_loudly(tmp_path):
    from qaechi.parser.errors import UnsupportedFormat

    mhtml = ("MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary=\"B\"\r\n\r\n"
             "--B\r\nContent-Type: image/png\r\n\r\nxx\r\n--B--\r\n")
    with pytest.raises(UnsupportedFormat):
        load(write(tmp_path, "page.mht", mhtml))


def test_layout_tables_are_read_as_blocks(tmp_path):
    page = """<body><table role="presentation"><tr>
      <td><table><tr><th>품목</th><th>수량</th></tr><tr><td>A4 용지</td><td>10</td></tr></table></td>
      <td><h3>메모</h3><p>다음 주 납품</p></td></tr></table></body>"""
    [only] = load(write(tmp_path, "layout.html", page))
    assert only.text.splitlines() == ["| 품목 | 수량 |", "| --- | --- |", "| A4 용지 | 10 |",
                                      "### 메모", "다음 주 납품"]


def test_nested_lists_ordered_start_and_pre(tmp_path):
    page = """<body><ol start="3"><li>준비<ul><li>신분증</li><li>통장 사본</li></ul></li>
      <li>제출</li></ol><pre>코드  12
  들여쓴 줄</pre></body>"""
    [only] = load(write(tmp_path, "list.html", page))
    assert only.text.splitlines() == ["3. 준비", "  - 신분증", "  - 통장 사본", "4. 제출",
                                      "코드  12", "  들여쓴 줄"]


def test_headings_without_ids_get_a_css_path(tmp_path):
    page = "<body><div><p>머리말</p><h1>첫 장</h1><p>a</p></div><div><h2>둘째 장</h2></div></body>"
    pages = load(write(tmp_path, "css.html", page))
    assert [p.locator for p in pages] == [None, "body > div:nth-of-type(1) > h1",
                                          "body > div:nth-of-type(2) > h2"]
    assert pages[0].text == "머리말"


def test_h3_does_not_start_a_page(tmp_path):
    page = "<body><h2 id='a'>A</h2><h3 id='b'>B</h3><p>x</p></body>"
    [only] = load(write(tmp_path, "h3.html", page))
    assert only.text.splitlines() == ["## A", "### B", "x"]


def test_low_main_share_is_noted(tmp_path):
    chrome = "<nav>" + "메뉴 항목 " * 400 + "</nav>"
    page = f"<body>{chrome}<main><p>짧은 본문</p></main></body>"
    [only] = load(write(tmp_path, "thin.html", page))
    assert only.text == "짧은 본문"
    assert "QAECHI_HTML_MAIN=off" in only.meta["notes"][0]


def test_article_header_is_kept_inside_main(tmp_path):
    page = """<body><header class="site-header">사이트 로고</header><article>
      <header class="article-header"><h1>기사 제목</h1><p class="byline">2026-12-07</p></header>
      <p>본문</p></article><footer>주소</footer></body>"""
    [only] = load(write(tmp_path, "article.html", page))
    assert only.text.splitlines() == ["# 기사 제목", "2026-12-07", "본문"]


def test_empty_and_xml_declared_documents(tmp_path):
    assert load(write(tmp_path, "empty.html", ""))[0].text == ""
    xhtml = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
             "<body><p>XHTML 본문</p></body></html>")
    assert load(write(tmp_path, "doc.xhtml", xhtml))[0].text == "XHTML 본문"


def test_tables_survive_chunking_and_quotes_verify(tmp_path):
    rows = "".join(f"<tr><td>항목 {i}</td><td>{i * 1000:,}</td></tr>" for i in range(60))
    page = (f"<body><h1 id='top'>정산</h1><p>{'설명 문장입니다. ' * 120}</p>"
            f"<table><tr><th>항목</th><th>금액</th></tr>{rows}</table></body>")
    pages = load(write(tmp_path, "big.html", page))
    chunks = chunk_pages(pages, "settlement", None)
    tables = [c for c in chunks if "| 항목 59 | 59,000 |" in c.content]
    assert len(tables) == 1 and "| 항목 | 금액 |" in tables[0].content
    rng = random.Random(7)
    for _ in range(30):
        line = rng.choice([x for x in pages[0].text.splitlines() if len(x) > 8])
        start = rng.randrange(0, len(line) - 6)
        assert find_chunk(line[start:start + 6], chunks) is not None


def test_extractor_picks_the_deepest_block_with_its_text(monkeypatch):
    pytest.importorskip("trafilatura")
    monkeypatch.undo()
    body = "".join(f"<p>본문 문단 {i}번은 충분히 긴 문장으로 이루어져 있습니다.</p>" for i in range(8))
    page = (f"<html><body><div id='wrap'><div class='menu'><a>메뉴</a></div>"
            f"<div class='post-body' id='post'>{body}</div></div></body></html>")
    doc = htmlmod.parse_html(page)
    assert "메뉴" not in doc.sections[0][1]
    assert "본문 문단 7번" in doc.sections[0][1]


# --- locator and sourceUrl (contracts 1.2) ----------------------------------------------

def test_chunks_and_provenance_carry_the_section_locator(tmp_path):
    from qaechi.parser.pipeline.extract import output_model, to_output
    from qaechi.parser.schemas import FieldSpec

    pages = load(write(tmp_path, "notice.html", NOTICE))
    chunks = chunk_pages(pages, "notice", None)
    assert {c.locator for c in chunks} == {"#notice-title", "#files"}
    fields = [FieldSpec(name="phone"), FieldSpec(name="form")]
    data = output_model(fields, lines=False).model_validate({
        "phone": {"value": "02-123-4567", "quote": "전화: 02-123-4567", "confidence": 0.9},
        "form": {"value": "신청서.pdf", "quote": "신청서.pdf", "confidence": 0.8},
    })
    out = to_output("d", fields, False, data, chunks)
    assert out.fields["phone"].provenance.locator == "#notice-title"
    assert out.fields["phone"].provenance.page == 1
    assert out.fields["form"].provenance.locator == "#files"
    assert out.fields["form"].provenance.page == 2


def test_paged_formats_have_no_locator():
    from qaechi.parser.pipeline.load import Page

    assert chunk_pages([Page(1, "plain text")], "x", None)[0].locator is None


def test_source_url_is_returned_and_reaches_plugins(ledger_csv):
    from qaechi.parser import parse, registry
    from qaechi.parser.schemas import FieldValue

    seen = {}

    @registry.register("url_probe", doc_types={"probe"}, extensions=(".csv",))
    def probe(doc):
        seen["url"] = doc.source_url
        return registry.ParseOutput(fields={"rows": FieldValue(value=1, confidence=1)})

    try:
        url = "https://intranet.example.com/ledger?id=7"
        result = parse(str(ledger_csv), "probe", source_url=url)
        assert result.source_url == url and seen["url"] == url
        body = result.model_dump(mode="json", by_alias=True)
        assert body["sourceUrl"] == url
        assert parse(str(ledger_csv), "probe").source_url is None
    finally:
        registry.unregister("url_probe")


def test_cached_result_takes_the_new_requests_source_url():
    from datetime import datetime, timezone

    from qaechi.parser import cache
    from qaechi.parser.schemas import Extraction

    old = Extraction(id="r1", document_id="d", doc_type="t", route="llm",
                     created_at=datetime.now(timezone.utc), source_url="https://a.example/1")
    new = cache.reuse(old, result_id="r2", job_id=None, document_id="d2",
                      created_at=datetime.now(timezone.utc), source_url="https://a.example/2")
    assert new.source_url == "https://a.example/2"
