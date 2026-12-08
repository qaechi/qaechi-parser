# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""OCR quality baseline: read the 9 sample pages and fail when OCR got clearly worse.

    pip install -e ".[ocr]"          # and Tesseract with Korean data (tesseract-ocr-kor)
    python benchmarks/ocr_baseline.py            # compare with benchmarks/ocr/baseline.json
    python benchmarks/ocr_baseline.py --update   # write the measured values as the baseline

The pages (benchmarks/ocr/samples, drawn by benchmarks/ocr/make_samples.py) are three
synthetic Korean documents (a notice, an invoice with a ruled table, a card ledger), each
clean, scanned (0.8 degree tilt, blur, grey paper, specks) and faxed (120 dpi, binarized,
JPEG). Each goes through `load(..., ocr=...)` as an image file, so preprocessing (deskew,
rule removal) and Tesseract are measured together. Scores per page:

  cer      character errors per truth character, whitespace and table pipes ignored
  lines    share of truth lines found verbatim (quote normalization) in the text: what the
           evidence check would find
  numbers  share of the truth's numbers (digits with , . -) read exactly

It fails when one page's cer rises by more than PAGE_CER, or its numbers fall by more than
PAGE_NUMBERS, or the mean cer rises by more than MEAN_CER, or the mean numbers fall by more
than MEAN_NUMBERS. The margins allow for Tesseract builds that differ a little (CI's apt
package against a local one). When OCR gets better, run --update so the gain is kept.
The pages are synthetic and clean compared with real scans: they catch regressions, they do
not say how well real documents read.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qaechi.parser.pipeline import ocr  # noqa: E402
from qaechi.parser.pipeline.load import load  # noqa: E402

SAMPLES = ROOT / "benchmarks" / "ocr" / "samples"
BASELINE = ROOT / "benchmarks" / "ocr" / "baseline.json"
DOCS = ("notice", "invoice", "ledger")
VARIANTS = ("clean", "scan", "fax")
SETTINGS = ocr.OcrSettings(engine="tesseract", lang="kor+eng", dpi=300, max_pages=50,
                           page_timeout=120)

PAGE_CER = 0.05
PAGE_NUMBERS = 0.10
MEAN_CER = 0.02
MEAN_NUMBERS = 0.04

NUM = re.compile(r"\d[\d,.\-]*\d|\d")


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\s*\|\s*", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def squash(text: str) -> str:
    return re.sub(r"[\s|]", "", unicodedata.normalize("NFKC", text))


def cer(ref: str, hyp: str) -> float:
    a, b = squash(ref), squash(hyp)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] / max(len(a), 1)


def score(truth: str, text: str) -> dict[str, float]:
    lines = [ln for ln in truth.splitlines() if ln.strip()]
    hay = norm(text)
    nums = NUM.findall(truth)
    found = NUM.findall(text)
    return {
        "cer": round(cer(truth, text), 4),
        "lines": round(sum(norm(ln) in hay for ln in lines) / len(lines), 3),
        "numbers": round(sum(n in found for n in nums) / max(len(nums), 1), 3),
    }


def measure() -> dict:
    pages: dict[str, dict[str, float]] = {}
    for doc in DOCS:
        truth = (SAMPLES / f"{doc}.txt").read_text(encoding="utf-8")
        for variant in VARIANTS:
            name = f"{doc}-{variant}"
            t0 = time.perf_counter()
            text = "\n".join(p.text for p in load(str(SAMPLES / f"{name}.png"), ocr=SETTINGS))
            sec = time.perf_counter() - t0
            pages[name] = score(truth, text)
            r = pages[name]
            print(f"{name:15s} cer={r['cer']:.3f} lines={r['lines']:.2f} "
                  f"numbers={r['numbers']:.2f} {sec:5.2f}s", flush=True)
    mean = {k: round(sum(p[k] for p in pages.values()) / len(pages), 4)
            for k in ("cer", "lines", "numbers")}
    print(f"{'mean':15s} cer={mean['cer']:.3f} lines={mean['lines']:.2f} "
          f"numbers={mean['numbers']:.2f}")
    return {"engine": ocr.engine_version(safe=True), "mean": mean, "pages": pages}


def compare(now: dict, base: dict) -> list[str]:
    failures = []
    for name, b in base["pages"].items():
        n = now["pages"].get(name)
        if n is None:
            failures.append(f"{name}: not measured")
            continue
        if n["cer"] > b["cer"] + PAGE_CER:
            failures.append(f"{name}: cer {b['cer']:.3f} -> {n['cer']:.3f}")
        if n["numbers"] < b["numbers"] - PAGE_NUMBERS:
            failures.append(f"{name}: numbers {b['numbers']:.2f} -> {n['numbers']:.2f}")
    bm, nm = base["mean"], now["mean"]
    if nm["cer"] > bm["cer"] + MEAN_CER:
        failures.append(f"mean: cer {bm['cer']:.3f} -> {nm['cer']:.3f}")
    if nm["numbers"] < bm["numbers"] - MEAN_NUMBERS:
        failures.append(f"mean: numbers {bm['numbers']:.2f} -> {nm['numbers']:.2f}")
    return failures


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--update", action="store_true", help="write the result as the baseline")
    args = ap.parse_args()
    now = measure()
    if args.update:
        BASELINE.write_text(json.dumps(now, ensure_ascii=False, indent=1) + "\n",
                            encoding="utf-8", newline="\n")
        print(f"wrote {BASELINE.relative_to(ROOT)}")
        return 0
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    print(f"baseline engine: {base['engine']}; this run: {now['engine']}")
    failures = compare(now, base)
    for f in failures:
        print(f"WORSE {f}")
    if failures:
        print("OCR quality fell below the baseline (benchmarks/ocr/baseline.json).")
        return 1
    print("OCR quality is within the baseline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
