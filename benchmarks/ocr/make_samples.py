# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Draw the OCR baseline's 9 synthetic scanned pages and their truth text.

    python benchmarks/ocr/make_samples.py [FONT_DIR]     # default C:/Windows/Fonts

The pages in benchmarks/ocr/samples/ were drawn once with this script and are kept in the
repository, so the baseline (benchmarks/ocr_baseline.py) reads the same pixels everywhere and
CI needs no fonts. Rerun it only to change the samples, then rerun the baseline with --update.

Each document is drawn at 200 dpi (A4) with Malgun Gothic (sans) or Batang (serif), then:
  clean  - as drawn
  scan   - 0.8 degree rotation, slight blur, grey paper, speckle noise
  fax    - 120 dpi, binarized, JPEG quality 35
Writes samples/<name>-<variant>.png and samples/<name>.txt (the truth, one line per drawn
line; table rows as cells joined by " | ").
"""

import io
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent / "samples"
FONT_DIR = Path(sys.argv[1] if len(sys.argv) > 1 else "C:/Windows/Fonts")
FONTS = {"sans": FONT_DIR / "malgun.ttf", "serif": FONT_DIR / "batang.ttc"}

W, H = 1654, 2339  # A4 at 200 dpi

DOCS = {
    "notice": ("serif", [
        ("h", "한국데이터진흥원 공고 제2026-117호"),
        ("p", "2026년 공공데이터 품질관리 지원사업 수행기관 선정 결과를 다음과 같이 공고합니다."),
        ("p", "1. 사업명: 공공데이터 품질진단 및 개선 지원"),
        ("p", "2. 선정기관: 주식회사 큐에이데이터 (사업자등록번호 214-87-01234)"),
        ("p", "3. 계약금액: 금 일억이천삼백만원정 (₩123,000,000, 부가세 포함)"),
        ("p", "4. 계약기간: 2026. 12. 15. ~ 2027. 6. 30. (6.5개월)"),
        ("p", "5. 문의: 데이터품질팀 (02-3456-7890, quality@example.or.kr)"),
        ("p", "이의가 있는 경우 공고일로부터 7일 이내에 서면으로 제출하여 주시기 바랍니다."),
        ("p", "2026년 12월 8일"),
        ("h", "한국데이터진흥원장"),
    ]),
    "invoice": ("sans", [
        ("h", "거래명세서"),
        ("p", "공급자: 주식회사 한빛상사   등록번호: 107-81-45678"),
        ("p", "공급받는자: 큐에치테크 주식회사   작성일자: 2026-11-30"),
        ("t", [["품목", "규격", "수량", "단가", "공급가액"],
               ["A4 복사용지", "80g 2500매", "12", "24,500", "294,000"],
               ["토너 카트리지", "TN-2480", "3", "87,000", "261,000"],
               ["무선 마우스", "M190", "15", "12,900", "193,500"],
               ["모니터 받침대", "MS-02", "4", "31,250", "125,000"]]),
        ("p", "공급가액 합계: 873,500원"),
        ("p", "세액(10%): 87,350원"),
        ("p", "합계금액: 960,850원"),
        ("p", "입금계좌: 신한은행 140-012-345678 (예금주: 주식회사 한빛상사)"),
    ]),
    "ledger": ("sans", [
        ("h", "11월 법인카드 사용내역"),
        ("t", [["일자", "가맹점", "적요", "금액"],
               ["11-03", "스타벅스 역삼점", "고객 미팅", "18,900"],
               ["11-07", "코레일 서울역", "부산 출장 KTX", "119,600"],
               ["11-12", "쿠팡(주)", "사무용품", "(3,200)"],
               ["11-18", "AWS Korea", "클라우드 사용료", "1,284,330"],
               ["11-25", "교보문고 광화문점", "도서 구입", "47,700"]]),
        ("p", "합계 1,467,330원 (환불 3,200원 차감)"),
        ("p", "비고: 11-12 건은 반품에 따른 취소분임."),
    ]),
}


def draw(kind: str, items: list) -> tuple[Image.Image, list[str]]:
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    body = ImageFont.truetype(FONTS[kind], 34)
    head = ImageFont.truetype(FONTS[kind], 52)
    y, lines = 160, []
    for typ, val in items:
        if typ == "h":
            d.text((W // 2, y), val, font=head, fill=0, anchor="ma")
            y += 110
            lines.append(val)
        elif typ == "p":
            d.text((150, y), val, font=body, fill=0)
            y += 70
            lines.append(val)
        else:
            cols = len(val[0])
            cw = (W - 300) // cols
            for r, row in enumerate(val):
                for c, cell in enumerate(row):
                    x0 = 150 + c * cw
                    d.rectangle((x0, y, x0 + cw, y + 64), outline=0, width=2)
                    right = c >= cols - 3 and r > 0 and any(ch.isdigit() for ch in cell)
                    if right:
                        d.text((x0 + cw - 16, y + 14), cell, font=body, fill=0, anchor="ra")
                    else:
                        d.text((x0 + 16, y + 14), cell, font=body, fill=0)
                y += 64
                lines.append(" | ".join(row))
            y += 50
    return img, lines


def scan(img: Image.Image, rnd: random.Random) -> Image.Image:
    img = img.rotate(0.8, resample=Image.BICUBIC, expand=False, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(0.9))
    px = img.load()
    for _ in range(W * H // 400):
        x, y = rnd.randrange(W), rnd.randrange(H)
        px[x, y] = rnd.choice((0, 90, 160))
    return img.point(lambda v: int(v * 0.88 + 18))  # grey paper


def fax(img: Image.Image) -> Image.Image:
    small = img.resize((W * 120 // 200, H * 120 // 200), Image.BILINEAR)
    small = small.point(lambda v: 0 if v < 150 else 255)
    buf = io.BytesIO()
    small.convert("RGB").save(buf, "JPEG", quality=35)
    return Image.open(buf).convert("L")


OUT.mkdir(parents=True, exist_ok=True)
rnd = random.Random(7)
for name, (kind, items) in DOCS.items():
    img, truth = draw(kind, items)
    (OUT / f"{name}.txt").write_text("\n".join(truth) + "\n", encoding="utf-8", newline="\n")
    variants = {"clean": img, "scan": scan(img, rnd), "fax": fax(img)}
    for v, im in variants.items():
        dpi = 120 if v == "fax" else 200
        im.save(OUT / f"{name}-{v}.png", optimize=True, dpi=(dpi, dpi))
    print(name, len(truth), "lines")
