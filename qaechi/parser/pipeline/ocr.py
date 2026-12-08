# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""OCR for scanned PDF pages and image files. Off unless QAECHI_OCR=tesseract.

OCR text is what the engine read, not the source. The quote check still runs on it, but it
then proves only that a quote is in the OCR text, so every value from an OCR page carries
`provenance.ocr = true` and the result is never graded `yes` (nodes.save).

  PDF     only pages with no text layer, rendered by pypdfium2 at QAECHI_OCR_DPI
  image   .png .jpg .jpeg .tif .tiff, every frame of a multi-page TIFF

Before the engine, with numpy and Pillow (no OpenCV):

  1. grayscale, EXIF rotation applied
  2. deskew: the angle (within 5 degrees) at which rows of dark pixels line up best, when
     it is 1 degree or more
  3. table rules removed: long horizontal and vertical runs of dark pixels are painted white.
     Tesseract drops whole ruled tables otherwise (OCR-PLAN.md section 2)

Tesseract runs with `--psm 4` (one column of text of varying sizes), which kept table rows
together best in the survey. Limits: QAECHI_OCR_MAX_PAGES per document, MAX_SIDE pixels per
side (larger pages are scaled down), MAX_PIXELS for an image file before it is decoded, and
QAECHI_OCR_PAGE_TIMEOUT_SECONDS per page. Every limit that changes the output leaves a note.

Numbers are never corrected. `number_notes` only points at readings that look like OCR
errors seen in the survey: `1.284.330` (commas read as full stops) and a trailing 2, 7 or 8
where the word 원 was read as a digit (`8735002` for `873,500원`).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import config
from ..errors import UnsupportedFormat

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image

    from .load import Page

log = logging.getLogger(__name__)

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
# A4 at 600 dpi is 4961 x 7016; anything bigger is scaled down to this on its long side.
MAX_SIDE = 7000
# Refused before decoding: a small compressed file can unpack to gigabytes.
MAX_PIXELS = 60_000_000
TESSERACT_CONFIG = "--psm 4"
MAX_SKEW_DEGREES = 5.0
# Rotate only when the best angle stacks rows this much better than the page as it is.
MIN_SKEW_GAIN = 1.1
# Smaller tilts are left to Tesseract: on a noisy scan, resampling the page costs more than
# the tilt (survey pages: 0.8 degrees, CER 0.04 as is and 0.19 rotated; at 2 degrees 0.62
# as is and 0.30 rotated).
MIN_DESKEW_DEGREES = 1.0
INSTALL_HINT = ('OCR needs: pip install "qaechi-parser[ocr]" and the Tesseract program with its '
                'language data (Debian/Ubuntu: apt install tesseract-ocr tesseract-ocr-kor)')


class OcrUnavailable(RuntimeError):
    """QAECHI_OCR asks for an engine that is not installed."""

    error_code = "internal"


@dataclass(frozen=True)
class OcrSettings:
    engine: str
    lang: str
    dpi: int
    max_pages: int
    page_timeout: int

    @classmethod
    def from_config(cls) -> OcrSettings | None:
        """The settings in the environment, or None when QAECHI_OCR is off."""
        engine = config.ocr_engine()
        if engine == "off":
            return None
        return cls(engine=engine, lang=config.ocr_lang(), dpi=config.ocr_dpi(),
                   max_pages=config.ocr_max_pages(),
                   page_timeout=config.ocr_page_timeout_seconds())

    def cache_key(self) -> dict[str, Any]:
        return {"engine": self.engine, "version": engine_version(safe=True), "lang": self.lang,
                "dpi": self.dpi, "maxPages": self.max_pages}


@dataclass
class OcrPage:
    text: str
    # Mean word confidence from the engine, 0-100. None when no word was read.
    mean_confidence: float | None


def is_image(path: str) -> bool:
    return path.lower().endswith(IMAGE_EXTENSIONS)


@lru_cache(maxsize=1)
def _tesseract_version() -> str:
    try:
        import pytesseract
    except ImportError:
        raise OcrUnavailable(INSTALL_HINT) from None
    try:
        return str(pytesseract.get_tesseract_version())
    except pytesseract.TesseractNotFoundError:
        raise OcrUnavailable(INSTALL_HINT) from None


def engine_version(safe: bool = False) -> str:
    """The Tesseract version, e.g. `5.5.0`. With safe=True a missing engine is `unavailable`."""
    try:
        return _tesseract_version()
    except OcrUnavailable:
        if safe:
            return "unavailable"
        raise


def engine_label() -> str:
    return f"tesseract {engine_version(safe=True)}"


# --- preprocessing --------------------------------------------------------------------

def _gray(img: Image.Image) -> Image.Image:
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        # Transparent areas are paper, not ink.
        rgba = img.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(white, rgba)
    return img.convert("L")


def otsu_threshold(gray: np.ndarray) -> int:
    """The last gray level of the ink class (Otsu's method): ink is `gray <= threshold`."""
    import numpy as np

    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    total = hist.sum()
    if total == 0:
        return 128
    levels = np.arange(256, dtype=np.float64)
    weight = np.cumsum(hist)
    mass = np.cumsum(hist * levels)
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mass[-1] * weight - mass * total) ** 2 / (weight * (total - weight))
    between[~np.isfinite(between)] = 0
    return int(np.argmax(between))


def ink(gray: np.ndarray) -> np.ndarray:
    """True where the pixel is ink rather than paper."""
    return gray <= otsu_threshold(gray)


def skew_angle(dark: np.ndarray) -> float:
    """Degrees to rotate the page counter-clockwise (PIL `rotate`) so text rows are level.

    Rows of text are sharpest when the dark pixels, projected onto the vertical axis, pile
    up in the fewest bins. A sample of dark pixels is enough and keeps this fast.
    """
    import numpy as np

    ys, xs = np.nonzero(dark)
    if len(ys) < 500:
        return 0.0
    if len(ys) > 200_000:
        pick = np.random.default_rng(0).choice(len(ys), 200_000, replace=False)
        ys, xs = ys[pick], xs[pick]
    ys = ys - dark.shape[0] / 2
    xs = xs - dark.shape[1] / 2
    bins = dark.shape[0] + dark.shape[1]

    def score(deg: float) -> float:
        rad = np.deg2rad(deg)
        # Where each pixel would land vertically after PIL's counter-clockwise rotation.
        proj = -xs * np.sin(rad) + ys * np.cos(rad)
        hist = np.bincount((proj + bins / 2).astype(np.int64), minlength=bins)
        return float(np.square(hist, dtype=np.float64).sum())

    coarse = np.arange(-MAX_SKEW_DEGREES, MAX_SKEW_DEGREES + 1e-9, 0.25)
    best = max(coarse, key=score)
    fine = np.arange(best - 0.25, best + 0.25 + 1e-9, 0.05)
    best = max(fine, key=score)
    # A page with little text (a stamp, a logo) has no clear rows; leave it as it is.
    if score(best) < score(0.0) * MIN_SKEW_GAIN:
        return 0.0
    return round(float(best), 2)


def _long_runs(mask: np.ndarray, length: int) -> np.ndarray:
    """Pixels inside a horizontal run of at least `length` True values (an opening with a
    1 x length line, done with cumulative sums instead of OpenCV)."""
    import numpy as np

    h, w = mask.shape
    if w < length:
        return np.zeros_like(mask)
    acc = np.zeros((h, w + 1), np.int32)
    np.cumsum(mask, axis=1, dtype=np.int32, out=acc[:, 1:])
    full = (acc[:, length:] - acc[:, :-length]) == length  # window starting at j is all dark
    starts = np.zeros((h, full.shape[1] + 1), np.int32)
    np.cumsum(full, axis=1, dtype=np.int32, out=starts[:, 1:])
    x = np.arange(w)
    hi = np.minimum(x, w - length) + 1
    lo = np.maximum(x - length + 1, 0)
    return (starts[:, hi] - starts[:, lo]) > 0


def _grow(mask: np.ndarray) -> np.ndarray:
    """One pixel in every direction (3 x 3 dilation), to take the rule's soft edges too."""
    import numpy as np

    out = mask.copy()
    padded = np.pad(mask, 1)
    h, w = mask.shape
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            out |= padded[dy:dy + h, dx:dx + w]
    return out


def _column_width(mask: np.ndarray, rows: np.ndarray, cap: int) -> np.ndarray:
    """For the given rows, the length of the vertical run of True each pixel is in (0 where
    False), counted at most `cap` pixels up and down. Only these rows and their neighbours are
    read, so a page with a few rules costs little."""
    import numpy as np

    h = mask.shape[0]
    here = mask[rows]
    width = here.astype(np.int32)
    for step in (-1, 1):
        alive = here.copy()
        for k in range(1, cap + 1):
            at = rows + step * k
            inside = (at >= 0) & (at < h)
            alive &= mask[np.clip(at, 0, h - 1)] & inside[:, None]
            if not alive.any():
                break
            width += alive
    return width


def _mostly(part: np.ndarray, whole: np.ndarray, length: int) -> np.ndarray:
    """Pixels of `whole` where, in the `length` pixels around them along the row, at least
    half of `whole` is also `part`."""
    import numpy as np

    def window_sum(m: np.ndarray) -> np.ndarray:
        h, w = m.shape
        acc = np.zeros((h, w + 1), np.int32)
        np.cumsum(m, axis=1, dtype=np.int32, out=acc[:, 1:])
        x = np.arange(w)
        half = length // 2
        return acc[:, np.minimum(x + half + 1, w)] - acc[:, np.maximum(x - half, 0)]

    return whole & (2 * window_sum(part) >= window_sum(whole))


def rule_mask(dark: np.ndarray) -> np.ndarray:
    """Table rules: thin dark runs longer than about 1/28 of the page's short side (60 px at
    200 dpi on A4).

    A large letter's stroke (the stem of a heading's 1 or l, the side of a 0) can be that
    long too, but it is thick, and erasing it turns 1,284,330 into ^,284.330. So a long run
    counts only where it is thin: among the long runs themselves (so where rules cross, each
    keeps its own thickness) and, for at least half its length, in all the ink (so the outer
    edge of a thick stroke is not a thin line; ink touching a rule here and there is
    allowed).
    """
    import numpy as np

    length = max(40, min(dark.shape) // 28)
    thick = max(3, length // 10)

    def thin_runs(d: np.ndarray) -> np.ndarray:  # horizontal rules in d (C-contiguous)
        long = _long_runs(d, length)
        rows = np.flatnonzero(long.any(axis=1))
        out = np.zeros_like(d)
        if rows.size:
            cand = long[rows] & (_column_width(long, rows, thick) <= thick)
            clear = cand & (_column_width(d, rows, thick) <= thick)
            out[rows] = _long_runs(_mostly(clear, cand, length), length)
        return out

    return _grow(thin_runs(dark) | thin_runs(np.ascontiguousarray(dark.T)).T)


def preprocess(img: Image.Image) -> tuple[Image.Image, float]:
    """Grayscale, deskew and rule removal. Returns the image and the skew corrected."""
    import numpy as np
    from PIL import Image

    gray = _gray(img)
    arr = np.asarray(gray)
    dark = ink(arr)
    # Filled areas take the paper's tone, not white: pure white on grey paper (a scan) adds
    # a third level that throws off Tesseract's own binarization.
    paper = int(np.median(arr[~dark])) if (~dark).any() else 255
    angle = skew_angle(dark)
    if abs(angle) >= MIN_DESKEW_DEGREES:
        gray = gray.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True,
                           fillcolor=paper)
        arr = np.asarray(gray)
        dark = ink(arr)
    else:
        angle = 0.0
    cleaned = arr.copy()
    cleaned[rule_mask(dark)] = paper
    return Image.fromarray(cleaned), angle


# --- engine ---------------------------------------------------------------------------

def mean_confidence(tsv: str) -> float | None:
    """Mean word confidence (0-100) from Tesseract's TSV output. None when no word was read."""
    rows = tsv.splitlines()
    if not rows:
        return None
    head = rows[0].split("\t")
    try:
        conf_at, text_at = head.index("conf"), head.index("text")
    except ValueError:
        return None
    confs: list[float] = []
    for row in rows[1:]:
        cells = row.split("\t")
        if len(cells) <= max(conf_at, text_at) or not cells[text_at].strip():
            continue
        try:
            conf = float(cells[conf_at])
        except ValueError:
            continue
        if conf >= 0:
            confs.append(conf)
    return round(sum(confs) / len(confs), 1) if confs else None


def clean_text(text: str) -> str:
    """Tesseract's text output without the page-end form feed and trailing spaces."""
    lines = [line.rstrip() for line in text.replace("\f", "").splitlines()]
    return "\n".join(lines).strip("\n")


def ocr_image(img: Image.Image, settings: OcrSettings) -> OcrPage:
    """Read one page image. Raises TimeoutError past the page time limit.

    One Tesseract run writes the text (its own line and word spacing, which keeps Korean
    words whole better than rebuilding lines from word boxes) and the TSV for confidence.
    """
    from pytesseract import pytesseract as tess

    engine_version()  # a clear message when Tesseract is missing
    with tess.save(img) as (base, input_file):
        try:
            tess.run_tesseract(input_file, base, "txt", lang=settings.lang,
                               config=f"{TESSERACT_CONFIG} -c tessedit_create_tsv=1",
                               timeout=settings.page_timeout)
        except RuntimeError as exc:
            if "timeout" in str(exc).lower():
                raise TimeoutError(f"OCR took over {settings.page_timeout}s") from None
            raise
        text = Path(f"{base}.txt").read_text(encoding="utf-8")
        tsv = Path(f"{base}.tsv").read_text(encoding="utf-8")
    return OcrPage(text=clean_text(text), mean_confidence=mean_confidence(tsv))


# --- documents ------------------------------------------------------------------------

@dataclass
class _Report:
    """What OCR did to one document, for the notes and `payload.ocr`."""

    settings: OcrSettings
    read: list[int]
    confidence: dict[str, float]
    notes: list[str]
    deskewed: dict[str, float]

    @classmethod
    def new(cls, settings: OcrSettings) -> _Report:
        return cls(settings=settings, read=[], confidence={}, notes=[], deskewed={})

    def apply(self, pages: list[Page]) -> None:
        if not pages:
            return
        meta = pages[0].meta
        notes = list(meta.get("notes", []))
        if self.read:
            s = self.settings
            notes.insert(0, f"ocr: read {len(self.read)} page(s) with {engine_label()} "
                            f"({s.lang}, {s.dpi} dpi): {_shown(self.read)}; values from them are "
                            "OCR readings, check them against the paper")
        notes.extend(self.notes)
        if notes:
            meta["notes"] = notes
        meta["ocr"] = {"engine": self.settings.engine, "version": engine_version(safe=True),
                       "lang": self.settings.lang, "dpi": self.settings.dpi,
                       "pages": self.read, "meanConfidence": self.confidence,
                       "deskewDegrees": self.deskewed}


def _shown(numbers: list[int], limit: int = 20) -> str:
    return ", ".join(map(str, numbers[:limit])) + (" ..." if len(numbers) > limit else "")


def _read_into(page: Page, img: Image.Image, settings: OcrSettings, report: _Report) -> None:
    cleaned, angle = preprocess(img)
    try:
        result = ocr_image(cleaned, settings)
    except TimeoutError as exc:
        report.notes.append(f"ocr: page {page.page_no} not read: {exc}")
        return
    page.kind = "ocr"
    page.text = result.text
    report.read.append(page.page_no)
    if result.mean_confidence is not None:
        report.confidence[str(page.page_no)] = result.mean_confidence
    if angle:
        report.deskewed[str(page.page_no)] = angle


def _fit(img: Image.Image, label: str, report: _Report) -> Image.Image:
    if max(img.size) <= MAX_SIDE:
        return img
    from PIL import Image

    ratio = MAX_SIDE / max(img.size)
    size = (max(1, int(img.width * ratio)), max(1, int(img.height * ratio)))
    report.notes.append(f"ocr: {label} is {img.width}x{img.height} px, read scaled down to "
                        f"{size[0]}x{size[1]}")
    return img.resize(size, Image.Resampling.LANCZOS)


def ocr_pdf_pages(path: str, pages: list[Page], settings: OcrSettings,
                  password: str | None = None) -> None:
    """OCR the pages of a PDF that have no text layer, in place (Page.kind becomes `ocr`)."""
    from .load import PDF_LOCK, empty_pages

    todo = empty_pages(pages)
    if not todo:
        return
    engine_version()  # fail before rendering anything when Tesseract is missing
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise OcrUnavailable(INSTALL_HINT) from None
    report = _Report.new(settings)
    skipped = todo[settings.max_pages:]
    by_no = {p.page_no: p for p in pages}
    with PDF_LOCK:
        pdf = pdfium.PdfDocument(path, password=password)
    try:
        for no in todo[:settings.max_pages]:
            # PDFium is not thread-safe: render under the lock, run the engine outside it.
            with PDF_LOCK:
                page = pdf[no - 1]
                try:
                    width, height = page.get_size()
                    scale = settings.dpi / 72
                    if max(width, height) * scale > MAX_SIDE:
                        scale = MAX_SIDE / max(width, height)
                        report.notes.append(f"ocr: page {no} rendered at {round(scale * 72)} dpi "
                                            f"to stay under {MAX_SIDE} px")
                    img = page.render(scale=scale, grayscale=True).to_pil()
                finally:
                    page.close()
            _read_into(by_no[no], img, settings, report)
    finally:
        with PDF_LOCK:
            pdf.close()
    if skipped:
        report.notes.append(f"ocr: QAECHI_OCR_MAX_PAGES={settings.max_pages} reached, "
                            f"{len(skipped)} page(s) not read: {_shown(skipped)}")
    report.apply(pages)


def _frames(path: str) -> Iterator[tuple[int, int, Image.Image]]:
    """(frame number, frame count, frame) for an image file, after the size checks."""
    from PIL import Image, UnidentifiedImageError

    try:
        img = Image.open(path)
    except Image.DecompressionBombError as exc:
        raise UnsupportedFormat(f"image too large to read: {exc}") from None
    except UnidentifiedImageError:
        raise UnsupportedFormat("not a readable image file") from None
    with img:
        if img.width * img.height > MAX_PIXELS:
            raise UnsupportedFormat(f"image too large to read: {img.width}x{img.height} px, "
                                    f"limit {MAX_PIXELS:,} pixels")
        count = getattr(img, "n_frames", 1)
        for i in range(count):
            img.seek(i)
            if img.width * img.height > MAX_PIXELS:
                raise UnsupportedFormat(f"image frame {i + 1} too large to read: "
                                        f"{img.width}x{img.height} px")
            yield i + 1, count, img.copy()


def load_image(path: str, settings: OcrSettings) -> list[Page]:
    """An image file as pages, one per frame (multi-page TIFF), read by OCR."""
    from .load import Page

    engine_version()
    report = _Report.new(settings)
    pages: list[Page] = []
    count = 1
    for no, count, frame in _frames(path):
        if no > settings.max_pages:
            break
        page = Page(page_no=no, text="", kind="ocr")
        pages.append(page)
        _read_into(page, _fit(frame, f"page {no}", report), settings, report)
    if count > settings.max_pages:
        report.notes.append(f"ocr: QAECHI_OCR_MAX_PAGES={settings.max_pages} reached, "
                            f"{count - settings.max_pages} page(s) not read: "
                            f"{_shown(list(range(settings.max_pages + 1, count + 1)))}")
    report.apply(pages)
    return pages


# --- number checks --------------------------------------------------------------------

# 1.284.330 or 24.500: digits grouped in threes by full stops, the way OCR misreads commas.
_DOT_GROUPS = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})+(?![\d.,])")
# 873,5002 or 8735002 (not followed by 원): a round amount with 원 read as 2, 7 or 8.
_WON_TAIL = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d{2,}00)([278])(?![\d.,])(?!\s*원)")


def number_notes(name: str, quote: str | None) -> list[str]:
    """Notes for numbers in an OCR quote that look misread. The value is never changed."""
    if not quote:
        return []
    notes: list[str] = []
    for m in _DOT_GROUPS.finditer(quote):
        notes.append(f"{name}: {m.group()} looks like an OCR reading of "
                     f"{m.group().replace('.', ',')} (comma read as a full stop); check the paper")
    for m in _WON_TAIL.finditer(quote):
        notes.append(f"{name}: {m.group()} may end with a misread 원 ({m.group(1)}원?); "
                     "check the paper")
    return notes
