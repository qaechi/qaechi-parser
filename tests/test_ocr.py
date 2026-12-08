# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""OCR (QAECHI_OCR=tesseract): scanned PDF pages, image files, provenance and notes.

Fixtures are drawn here with Pillow. Most tests replace the engine with a stand-in, so they
run without Tesseract; the tests at the end run the real engine and skip when Tesseract,
its Korean data or a CJK font is missing (CI installs tesseract-ocr-kor and fonts-noto-cjk).
"""

from __future__ import annotations

import io
import os
import shutil
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
ImageDraw = pytest.importorskip("PIL.ImageDraw")
ImageFont = pytest.importorskip("PIL.ImageFont")

from qaechi.parser import config  # noqa: E402
from qaechi.parser.errors import UnsupportedFormat  # noqa: E402
from qaechi.parser.pipeline import ocr  # noqa: E402
from qaechi.parser.pipeline.chunk import chunk_pages  # noqa: E402
from qaechi.parser.pipeline.load import empty_pages, load  # noqa: E402

SETTINGS = ocr.OcrSettings(engine="tesseract", lang="kor+eng", dpi=300, max_pages=50,
                           page_timeout=60)


# --- fixtures -------------------------------------------------------------------------

def _pdf(pages: list[tuple[bytes, dict[str, bytes]]]) -> bytes:
    """A PDF written by hand: each page is (content stream, {name: XObject object body})."""
    objs: list[bytes] = [b"", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for content, images in pages:
        xobjects = []
        for name, body in images.items():
            objs.append(body)
            xobjects.append(b"/%s %d 0 R" % (name.encode(), len(objs)))
        objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        contents = len(objs)
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << "
                    b"/Font << /F1 3 0 R >> /XObject << " + b" ".join(xobjects) + b" >> >> "
                    b"/Contents %d 0 R >>" % contents)
        kids.append(b"%d 0 R" % len(objs))
    objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[1] = b"<< /Type /Pages /Kids [" + b" ".join(kids) + b"] /Count %d >>" % len(kids)
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def _text_page(text: str) -> tuple[bytes, dict[str, bytes]]:
    return f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1"), {}


def _image_page(img: Image.Image) -> tuple[bytes, dict[str, bytes]]:
    """A page that is one full-page JPEG with no text layer: what a scanner writes."""
    buf = io.BytesIO()
    img.convert("L").save(buf, "JPEG", quality=90)
    data = buf.getvalue()
    body = (b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray "
            b"/BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n"
            % (img.width, img.height, len(data)) + data + b"\nendstream")
    return b"q 612 0 0 792 0 0 cm /Im1 Do Q", {"Im1": body}


def _blank(width: int = 1275, height: int = 1650) -> Image.Image:
    return Image.new("L", (width, height), 255)


@pytest.fixture
def fake_engine(monkeypatch):
    """Tesseract stand-in: every page reads as `fake_engine.text` (a list to vary per call)."""

    class Engine:
        text: str | list[str] = "scanned text"
        seen: list[Image.Image] = []

        def __call__(self, img, settings):
            self.seen.append(img)
            text = self.text.pop(0) if isinstance(self.text, list) else self.text
            if isinstance(text, Exception):
                raise text
            return ocr.OcrPage(text=text, mean_confidence=88.5)

    engine = Engine()
    engine.seen = []
    monkeypatch.setattr(ocr, "_tesseract_version", lambda: "5.5.0")
    monkeypatch.setattr(ocr, "ocr_image", engine)
    return engine


# --- settings -------------------------------------------------------------------------

def test_ocr_is_off_by_default_and_typos_fall_back(monkeypatch):
    assert config.ocr_engine() == "off" and ocr.OcrSettings.from_config() is None
    monkeypatch.setenv("QAECHI_OCR", "tesseract")
    assert ocr.OcrSettings.from_config() == SETTINGS
    monkeypatch.setenv("QAECHI_OCR", "tesserct")
    assert config.ocr_engine() == "off"
    monkeypatch.setenv("QAECHI_OCR_LANG", "kor+eng --oem 0")  # never passed to the command line
    monkeypatch.setenv("QAECHI_OCR_DPI", "2400")
    monkeypatch.setenv("QAECHI_OCR_MAX_PAGES", "0")
    assert (config.ocr_lang(), config.ocr_dpi(), config.ocr_max_pages()) == ("kor+eng", 300, 50)
    monkeypatch.setenv("QAECHI_OCR_LANG", "eng")
    monkeypatch.setenv("QAECHI_OCR_DPI", "200")
    assert (config.ocr_lang(), config.ocr_dpi()) == ("eng", 200)


def test_images_are_refused_while_ocr_is_off(tmp_path):
    path = tmp_path / "scan.png"
    _blank().save(path)
    with pytest.raises(UnsupportedFormat, match="QAECHI_OCR=tesseract"):
        load(str(path))


def test_missing_tesseract_says_what_to_install(monkeypatch, tmp_path):
    def missing():
        raise ocr.OcrUnavailable(ocr.INSTALL_HINT)

    monkeypatch.setattr(ocr, "_tesseract_version", missing)
    path = tmp_path / "scan.png"
    _blank().save(path)
    with pytest.raises(ocr.OcrUnavailable, match="tesseract-ocr-kor"):
        load(str(path), ocr=SETTINGS)
    assert ocr.engine_version(safe=True) == "unavailable"


# --- preprocessing --------------------------------------------------------------------

def _stripes() -> Image.Image:
    """Ten text-like rows of short dashes (no long runs, so they are not rules)."""
    img = _blank(1200, 900)
    draw = ImageDraw.Draw(img)
    for row in range(10):
        y = 100 + row * 70
        for x in range(100, 1100, 30):
            draw.rectangle((x, y, x + 18, y + 22), fill=0)
    return img


@pytest.mark.parametrize("tilt", [1.5, -2.0, 4.0])
def test_skew_is_measured_and_corrected(tilt):
    tilted = _stripes().rotate(tilt, resample=Image.Resampling.BICUBIC, expand=True,
                               fillcolor=255)
    arr = np.asarray(tilted)
    angle = ocr.skew_angle(ocr.ink(arr))
    assert abs(angle + tilt) <= 0.15
    _, corrected = ocr.preprocess(tilted)
    assert abs(corrected + tilt) <= 0.15


def test_a_level_or_slightly_tilted_page_is_not_rotated():
    _, angle = ocr.preprocess(_stripes())
    assert angle == 0.0
    tilted = _stripes().rotate(0.6, resample=Image.Resampling.BICUBIC, expand=True,
                               fillcolor=255)
    arr = np.asarray(tilted)
    assert abs(ocr.skew_angle(ocr.ink(arr)) + 0.6) <= 0.15  # measured, but left to Tesseract
    cleaned, angle = ocr.preprocess(tilted)
    assert angle == 0.0 and cleaned.size == tilted.size


def test_table_rules_are_removed_and_letters_stay():
    img = _blank(1275, 1650)
    draw = ImageDraw.Draw(img)
    draw.rectangle((100, 300, 1175, 700), outline=0, width=3)  # table border
    draw.line((100, 500, 1175, 500), fill=0, width=2)  # row rule
    draw.line((600, 300, 600, 700), fill=0, width=2)  # column rule
    draw.rectangle((200, 400, 225, 430), fill=0)  # a "letter" inside a cell
    cleaned, _ = ocr.preprocess(img)
    arr = np.asarray(cleaned)
    assert arr[500, 300:500].min() == 255  # the row rule is gone
    assert arr[350:450, 600].min() == 255  # the column rule is gone
    assert arr[300, 300:500].min() == 255  # the border is gone
    assert arr[405:425, 205:220].max() < 128  # the letter stays
    assert arr[295:306, 95:106].min() == 255  # the corner, where border rules cross, is gone
    assert arr[495:506, 595:606].min() == 255  # and where row and column rules cross


def test_large_letter_strokes_are_not_taken_for_rules():
    # A heading digit 1 on a small image: its stem is longer than a rule's minimum length,
    # but thick, and its flag and foot are short. Erasing it read 1,284,330 as ^,284.330.
    img = _blank(1600, 500)
    draw = ImageDraw.Draw(img)
    draw.rectangle((200, 150, 210, 260), fill=0)  # stem, 11 px wide, 111 px tall
    draw.rectangle((180, 150, 200, 160), fill=0)  # flag
    draw.rectangle((180, 250, 230, 260), fill=0)  # foot
    draw.rectangle((300, 150, 500, 165), fill=0)  # the bar of a large T, 16 px thick
    draw.ellipse((600, 120, 690, 260), outline=0, width=14)  # a large 0: its sides are long
    draw.line((100, 400, 1500, 400), fill=0, width=2)  # an underline rule
    ring = np.asarray(img)[120:261, 600:691] < 128
    cleaned, _ = ocr.preprocess(img)
    arr = np.asarray(cleaned)
    assert (arr[120:261, 600:691] < 128).sum() == ring.sum()  # the 0 keeps all its ink
    assert arr[150:261, 200:211].max() < 128  # the stem stays
    assert arr[150:166, 300:501].max() < 128  # the bar stays
    assert arr[399:402, 100:1500].min() == 255  # the rule is gone


def test_transparent_png_reads_as_white_paper():
    img = Image.new("RGBA", (1275, 1650), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((50, 50, 75, 80), fill=(0, 0, 0, 255))
    cleaned, _ = ocr.preprocess(img)
    arr = np.asarray(cleaned)
    assert arr[10, 10] == 255 and arr[70, 65] < 128


def test_engine_output_is_cleaned_and_confidence_averaged():
    assert ocr.clean_text("Invoice 2026-001  \nItem 30,000\n\nTotal\n\f") == (
        "Invoice 2026-001\nItem 30,000\n\nTotal")
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\t"
           "height\tconf\ttext\n"
           "1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t\n"
           "5\t1\t1\t1\t1\t1\t10\t10\t50\t20\t90.5\tInvoice\n"
           "5\t1\t1\t1\t1\t2\t70\t10\t50\t20\t79.5\t2026-001\n"
           "5\t1\t1\t1\t1\t3\t70\t10\t50\t20\t95\t \n")
    assert ocr.mean_confidence(tsv) == 85.0
    assert ocr.mean_confidence("") is None


# --- PDF pages ------------------------------------------------------------------------

def test_only_pdf_pages_without_text_are_read(tmp_path, fake_engine):
    pytest.importorskip("pdfplumber")
    pytest.importorskip("pypdfium2")
    path = tmp_path / "mixed.pdf"
    path.write_bytes(_pdf([_text_page("Contract page one"), _image_page(_blank()),
                           _text_page("Contract page three")]))
    fake_engine.text = "합계 1,284,330원"
    pages = load(str(path), pdf_engine="pdfplumber", ocr=SETTINGS)
    assert [p.kind for p in pages] == ["pdf", "ocr", "pdf"]
    assert "Contract page one" in pages[0].text and pages[1].text == "합계 1,284,330원"
    assert len(fake_engine.seen) == 1
    # 300 dpi: a US Letter page renders at about 2550 x 3300.
    width, height = fake_engine.seen[0].size
    assert abs(width - 2550) <= 1 and abs(height - 3300) <= 1
    meta = pages[0].meta
    assert meta["ocr"]["pages"] == [2] and meta["ocr"]["version"] == "5.5.0"
    assert meta["ocr"]["meanConfidence"] == {"2": 88.5}
    assert meta["notes"][0].startswith("ocr: read 1 page(s) with tesseract 5.5.0 (kor+eng, 300")


def test_pdf_with_ocr_off_is_unchanged(tmp_path, fake_engine):
    pytest.importorskip("pdfplumber")
    path = tmp_path / "mixed.pdf"
    path.write_bytes(_pdf([_text_page("Contract page one"), _image_page(_blank())]))
    pages = load(str(path), pdf_engine="pdfplumber")
    assert [p.kind for p in pages] == ["pdf", "pdf"] and empty_pages(pages) == [2]
    assert fake_engine.seen == [] and "ocr" not in pages[0].meta


def test_page_limit_leaves_the_rest_empty_with_a_note(tmp_path, fake_engine):
    pytest.importorskip("pdfplumber")
    pytest.importorskip("pypdfium2")
    path = tmp_path / "scan.pdf"
    path.write_bytes(_pdf([_image_page(_blank(200, 260)) for _ in range(4)]))
    limited = ocr.OcrSettings("tesseract", "kor+eng", 150, 2, 60)
    pages = load(str(path), pdf_engine="pdfplumber", ocr=limited)
    assert [p.kind for p in pages] == ["ocr", "ocr", "pdf", "pdf"]
    assert empty_pages(pages) == [3, 4]
    assert "ocr: QAECHI_OCR_MAX_PAGES=2 reached, 2 page(s) not read: 3, 4" in pages[0].meta["notes"]


def test_big_pages_render_under_the_size_limit(tmp_path, fake_engine, monkeypatch):
    pytest.importorskip("pdfplumber")
    pytest.importorskip("pypdfium2")
    monkeypatch.setattr(ocr, "MAX_SIDE", 1000)
    path = tmp_path / "scan.pdf"
    path.write_bytes(_pdf([_image_page(_blank(200, 260))]))
    pages = load(str(path), pdf_engine="pdfplumber", ocr=SETTINGS)
    assert max(fake_engine.seen[0].size) <= 1000
    assert any("rendered at 91 dpi to stay under 1000 px" in n for n in pages[0].meta["notes"])


def test_a_page_over_the_time_limit_stays_empty(tmp_path, fake_engine):
    pytest.importorskip("pdfplumber")
    pytest.importorskip("pypdfium2")
    path = tmp_path / "scan.pdf"
    path.write_bytes(_pdf([_image_page(_blank(200, 260)), _image_page(_blank(200, 260))]))
    fake_engine.text = [TimeoutError("OCR took over 60s"), "second page"]
    pages = load(str(path), pdf_engine="pdfplumber", ocr=SETTINGS)
    assert [p.kind for p in pages] == ["pdf", "ocr"] and pages[1].text == "second page"
    assert "ocr: page 1 not read: OCR took over 60s" in pages[0].meta["notes"]


# --- image files ----------------------------------------------------------------------

@pytest.mark.parametrize("name", ["scan.png", "scan.jpg", "scan.jpeg", "scan.tif", "SCAN.TIFF"])
def test_image_files_are_read(tmp_path, fake_engine, name):
    path = tmp_path / name
    _blank(600, 800).convert("RGB").save(path)
    [page] = load(str(path), ocr=SETTINGS)
    assert page.kind == "ocr" and page.page_no == 1 and page.text == "scanned text"


def test_multi_page_tiff_is_one_page_per_frame_up_to_the_limit(tmp_path, fake_engine):
    path = tmp_path / "fax.tif"
    frames = [_blank(300, 400) for _ in range(3)]
    frames[0].save(path, save_all=True, append_images=frames[1:])
    fake_engine.text = ["one", "two", "three"]
    pages = load(str(path), ocr=SETTINGS)
    assert [(p.page_no, p.text) for p in pages] == [(1, "one"), (2, "two"), (3, "three")]

    fake_engine.text = ["one", "two"]
    limited = ocr.OcrSettings("tesseract", "kor+eng", 300, 2, 60)
    pages = load(str(path), ocr=limited)
    assert len(pages) == 2
    assert "ocr: QAECHI_OCR_MAX_PAGES=2 reached, 1 page(s) not read: 3" in pages[0].meta["notes"]


def test_oversized_images_are_refused_before_decoding(tmp_path, fake_engine, monkeypatch):
    monkeypatch.setattr(ocr, "MAX_PIXELS", 100_000)
    path = tmp_path / "huge.png"
    _blank(500, 400).save(path)
    with pytest.raises(UnsupportedFormat, match="image too large"):
        load(str(path), ocr=SETTINGS)
    assert fake_engine.seen == []


def test_long_images_are_scaled_down_with_a_note(tmp_path, fake_engine, monkeypatch):
    monkeypatch.setattr(ocr, "MAX_SIDE", 500)
    path = tmp_path / "long.png"
    _blank(300, 1000).save(path)
    [page] = load(str(path), ocr=SETTINGS)
    assert fake_engine.seen[0].size == (150, 500)
    assert "ocr: page 1 is 300x1000 px, read scaled down to 150x500" in page.meta["notes"]


def test_not_an_image(tmp_path, fake_engine):
    path = tmp_path / "fake.png"
    path.write_text("not a picture", encoding="utf-8")
    with pytest.raises(UnsupportedFormat, match="not a readable image"):
        load(str(path), ocr=SETTINGS)


# --- chunks, provenance, notes --------------------------------------------------------

def test_ocr_chunks_are_marked_for_the_model_and_provenance(tmp_path, fake_engine):
    from qaechi.parser.pipeline.extract import output_model, to_output
    from qaechi.parser.schemas import FieldSpec

    path = tmp_path / "receipt.png"
    _blank().save(path)
    fake_engine.text = "가맹점 한빛문구\n합계 1.284.330"
    chunks = chunk_pages(load(str(path), ocr=SETTINGS), "receipt", None)
    assert chunks[0].ocr and chunks[0].content.startswith("[doc: receipt | p.1 | ocr]\n")
    fields = [FieldSpec(name="shop"), FieldSpec(name="total", kind="integer"),
              FieldSpec(name="date")]
    data = output_model(fields, lines=False).model_validate({
        "shop": {"value": "한빛문구", "quote": "가맹점 한빛문구", "confidence": 0.9},
        "total": {"value": 1284330, "quote": "not in the text", "page": 1, "confidence": 0.8},
        "date": {"value": None},
    })
    out = to_output("d", fields, False, data, chunks)
    assert out.fields["shop"].provenance.ocr is True
    assert out.fields["total"].provenance.ocr is True  # quote not found, but page 1 is OCR
    assert out.fields["date"].provenance is None


def test_text_pages_are_not_marked():
    from qaechi.parser.pipeline.load import Page

    [chunk] = chunk_pages([Page(1, "plain text", kind="pdf")], "x", None)
    assert not chunk.ocr and "ocr" not in chunk.content


@pytest.mark.parametrize("quote,expected", [
    ("합계 1.284.330", ["total: 1.284.330 looks like an OCR reading of 1,284,330"]),
    ("공급가액 24.500", ["total: 24.500 looks like an OCR reading of 24,500"]),
    ("합계 8735002", ["total: 8735002 may end with a misread 원 (873500원?)"]),
    ("합계 873,5007", ["total: 873,5007 may end with a misread 원 (873,500원?)"]),
    ("합계 1,284,330원", []),
    ("합계 8735002 원", []),
    ("2026.12.08 3.5% 1.25", []),
    ("연도 2002 금액 12,000", []),
    (None, []),
])
def test_number_notes(quote, expected):
    notes = ocr.number_notes("total", quote)
    assert len(notes) == len(expected)
    for note, start in zip(notes, expected):
        assert note.startswith(start) and note.endswith("check the paper")


# --- whole pipeline -------------------------------------------------------------------

class FakeStructured:
    def __init__(self, model, data):
        self.model, self.data = model, data

    def invoke(self, messages):
        return self.model.model_validate(self.data)


class FakeChat:
    def __init__(self, data):
        self.data = data
        self.prompts: list[str] = []

    def with_structured_output(self, model, method):
        if model.__name__ == "Verdict":
            return FakeStructured(model, {"binary_score": "yes"})
        return FakeStructured(model, self.data)


def _llm(monkeypatch, data):
    from qaechi.parser import llm

    monkeypatch.setattr(config, "llm_available", lambda: True)
    monkeypatch.setattr(llm, "chat_model", lambda: FakeChat(data))


def test_ocr_values_are_marked_noted_and_never_graded_yes(tmp_path, fake_engine, monkeypatch):
    from qaechi.parser import parse

    monkeypatch.setenv("QAECHI_OCR", "tesseract")
    fake_engine.text = "거래명세서\n공급가액 1.284.330\n합계 8735002"
    _llm(monkeypatch, {
        "supply": {"value": 1284330, "quote": "공급가액 1.284.330", "confidence": 0.9},
        "total": {"value": 8735002, "quote": "합계 8735002", "confidence": 0.7},
    })
    path = tmp_path / "invoice.png"
    _blank().save(path)
    result = parse(str(path), "invoice", fields=[{"name": "supply", "kind": "integer"},
                                                 {"name": "total", "kind": "integer"}])
    assert result.route == "llm"
    assert result.fields["supply"].provenance.ocr and result.fields["total"].provenance.ocr
    # Values are kept as the model returned them; nothing is corrected.
    assert result.fields["supply"].value == 1284330
    assert result.quote_check.checked == 2 and result.quote_check.not_in_source == []
    # The grader said yes over the OCR text; that is not enough for values read by OCR.
    assert result.groundedness == "unknown"
    notes = "\n".join(result.notes)
    assert "groundedness: 'yes' lowered to 'unknown' because 2 value(s) were read by OCR" in notes
    assert "fields.supply: 1.284.330 looks like an OCR reading of 1,284,330" in notes
    assert "fields.total: 8735002 may end with a misread 원" in notes
    assert notes.startswith("ocr: read 1 page(s) with tesseract 5.5.0")
    assert result.payload["ocr"]["pages"] == [1]
    body = result.model_dump(mode="json", by_alias=True)
    assert body["fields"]["total"]["provenance"]["ocr"] is True


def test_text_documents_keep_grade_yes_and_ocr_false(tmp_path, monkeypatch):
    from qaechi.parser import parse

    monkeypatch.setenv("QAECHI_OCR", "tesseract")
    path = tmp_path / "contract.txt"
    path.write_text("Party: Acme Corp", encoding="utf-8")
    _llm(monkeypatch, {"party": {"value": "Acme Corp", "quote": "Party: Acme Corp",
                                 "confidence": 0.9}})
    result = parse(str(path), "contract", fields=[{"name": "party"}])
    assert result.groundedness == "yes" and result.fields["party"].provenance.ocr is False
    assert "ocr" not in result.payload


def test_scanned_page_note_with_ocr_off_is_as_before(tmp_path, monkeypatch):
    pytest.importorskip("pdfplumber")
    from qaechi.parser import parse

    monkeypatch.setenv("QAECHI_PDF_ENGINE", "pdfplumber")
    path = tmp_path / "mixed.pdf"
    path.write_bytes(_pdf([_text_page("Party Acme Corp"), _image_page(_blank())]))
    _llm(monkeypatch, {"party": {"value": "Acme Corp", "quote": "Party Acme Corp",
                                 "confidence": 0.9}})
    result = parse(str(path), "contract", fields=[{"name": "party"}])
    assert "no text on 1 page(s): 2 (scanned? add OCR in front)" in result.notes
    assert result.groundedness == "yes"


def test_cache_key_follows_the_ocr_settings(tmp_path, monkeypatch, fake_engine):
    from qaechi.parser import cache
    from qaechi.parser.schemas import JobRequest

    image = tmp_path / "scan.png"
    _blank(100, 100).save(image)
    text = tmp_path / "notes.txt"
    text.write_text("x", encoding="utf-8")
    req = JobRequest(document_id="d", source="scan.png", doc_type="t")

    def keys():
        return cache.key_for(str(image), req, None), cache.key_for(str(text), req, None)

    off_image, off_text = keys()
    monkeypatch.setenv("QAECHI_OCR", "tesseract")
    on_image, on_text = keys()
    monkeypatch.setenv("QAECHI_OCR_LANG", "kor")
    kor_image, _ = keys()
    monkeypatch.setenv("QAECHI_OCR_DPI", "400")
    dpi_image, _ = keys()
    monkeypatch.setattr(ocr, "_tesseract_version", lambda: "5.6.0")
    new_engine, _ = keys()
    assert len({off_image, on_image, kor_image, dpi_image, new_engine}) == 5
    assert off_text == on_text  # OCR settings do not touch other formats


def test_health_reports_ocr(monkeypatch, fake_engine):
    pytest.importorskip("fastapi")
    from qaechi.parser import api

    assert api.health()["ocr"] == "off"
    monkeypatch.setenv("QAECHI_OCR", "tesseract")
    assert api.health()["ocr"] == "tesseract 5.5.0"


# --- the real engine ------------------------------------------------------------------

FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/malgun.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
)


def _cjk_font() -> str | None:
    named = os.getenv("QAECHI_TEST_CJK_FONT")
    if named:
        return named if Path(named).is_file() else None
    return next((f for f in FONT_CANDIDATES if Path(f).is_file()), None)


def _real_engine() -> None:
    pytesseract = pytest.importorskip("pytesseract")
    if shutil.which("tesseract") is None:
        pytest.skip("Tesseract is not installed")
    if "kor" not in pytesseract.get_languages():
        pytest.skip("Tesseract has no Korean data (tesseract-ocr-kor)")
    if _cjk_font() is None:
        pytest.skip("no CJK font (fonts-noto-cjk), set QAECHI_TEST_CJK_FONT")


INVOICE_LINES = ("거래명세서", "공급받는자 한빛문구 귀하")
INVOICE_ROWS = (("품목", "수량", "금액"), ("복사용지 A4", "12", "384,000"),
                ("토너 카트리지", "3", "900,330"), ("합계", "", "1,284,330"))


def _scan(skew: float = 0.0) -> Image.Image:
    """A 300 dpi A4 invoice: two lines of text and a ruled table, as a scanner sees it."""
    font = ImageFont.truetype(_cjk_font(), 44)
    img = _blank(2480, 3508)
    draw = ImageDraw.Draw(img)
    draw.text((250, 250), INVOICE_LINES[0], font=ImageFont.truetype(_cjk_font(), 80), fill=0)
    draw.text((250, 420), INVOICE_LINES[1], font=font, fill=0)
    cols, top, row_h = (250, 1100, 1550, 2230), 600, 110
    for r, row in enumerate(INVOICE_ROWS):
        y = top + r * row_h
        for c, cell in enumerate(row):
            draw.text((cols[c] + 30, y + 28), cell, font=font, fill=0)
    bottom = top + len(INVOICE_ROWS) * row_h
    for r in range(len(INVOICE_ROWS) + 1):
        draw.line((cols[0], top + r * row_h, cols[-1], top + r * row_h), fill=0, width=3)
    for x in cols:
        draw.line((x, top, x, bottom), fill=0, width=3)
    if skew:
        img = img.rotate(skew, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=255)
    return img


def _norm(text: str) -> str:
    from qaechi.parser.pipeline.verbatim import normalize

    return normalize(text)


@pytest.mark.parametrize("skew", [0.0, 0.8, 2.5])
def test_tesseract_reads_a_korean_invoice_image(tmp_path, skew):
    _real_engine()
    path = tmp_path / "invoice.png"
    _scan(skew).save(path)
    [page] = load(str(path), ocr=SETTINGS)
    text = _norm(page.text)
    assert page.kind == "ocr"
    assert _norm(INVOICE_LINES[0]) in text
    for amount in ("384,000", "900,330", "1,284,330"):
        assert amount in text, (amount, page.text)
    assert page.meta["ocr"]["version"] == ocr.engine_version()
    assert page.meta["ocr"]["meanConfidence"]["1"] > 70


def test_tesseract_reads_only_the_scanned_page_of_a_pdf(tmp_path):
    _real_engine()
    pytest.importorskip("pdfplumber")
    path = tmp_path / "mixed.pdf"
    path.write_bytes(_pdf([_text_page("Cover letter"), _image_page(_scan())]))
    pages = load(str(path), pdf_engine="pdfplumber", ocr=SETTINGS)
    assert [p.kind for p in pages] == ["pdf", "ocr"]
    assert "1,284,330" in pages[1].text
