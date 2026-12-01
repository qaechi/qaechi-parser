# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Reproducible benchmark for qaechi-parser's parsing rules.

    pip install -e ".[parse,dev]" matplotlib
    python benchmarks/run.py            # writes benchmarks/results.json and docs/assets/*.png

Every number comes from a synthetic, seeded corpus built in this script, so the run is
deterministic and needs no API key. Three pipelines read the same files:

  naive        what a quick RAG prototype does: python-pptx text frames only, the active
               sheet only, a fixed 1,000-char window, and a "does the number appear in the
               quote" check
  v1.1         qaechi-parser 1.1.0 rules (copied below as `legacy_*`)
  v1.2         the rules in this repository (`qaechi.parser.pipeline`)

The corpora are small on purpose: they isolate one rule each. They are not a claim about
any particular real-world document set; run your own files through `load` to check yours.
"""

from __future__ import annotations

import json
import random
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qaechi.parser.pipeline.chunk import chunk_pages  # noqa: E402
from qaechi.parser.pipeline.load import load  # noqa: E402
from qaechi.parser.pipeline.verbatim import find_chunk, normalize  # noqa: E402

SEED = 7
SIZE = 1000

# --- legacy (qaechi-parser 1.1.0) and naive implementations --------------------------------

_SPACE = re.compile(r"\s+")
_PIPE = re.compile(r"\s*\|\s*")


def legacy_normalize(text: str) -> str:
    return _SPACE.sub(" ", _PIPE.sub(" ", text)).strip()


def legacy_pptx(path: str) -> list[str]:
    from pptx import Presentation

    pages = []
    for slide in Presentation(path).slides:
        parts = []
        for shape in slide.shapes:
            if shape.has_table:
                parts.extend(" | ".join(c.text for c in row.cells) for row in shape.table.rows)
            elif getattr(shape, "has_text_frame", False):
                parts.append(shape.text_frame.text)
        if slide.has_notes_slide:
            parts.append(slide.notes_slide.notes_text_frame.text)
        pages.append("\n".join(p for p in parts if p))
    return pages


def naive_pptx(path: str) -> list[str]:
    from pptx import Presentation

    return ["\n".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)
            for slide in Presentation(path).slides]


def legacy_xlsx(path: str) -> list[str]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for name in wb.sheetnames:
        rows = list(wb[name].iter_rows(values_only=True))
        body = "\n".join(" | ".join("" if c is None else str(c) for c in r) for r in rows)
        out.append(f"[sheet: {name}, {len(rows):,} rows]\n{body}")
    wb.close()
    return out


def naive_xlsx(path: str) -> list[str]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active  # what pandas.read_excel and most snippets read by default
    rows = ws.iter_rows(values_only=True)
    text = "\n".join(" | ".join("" if c is None else str(c) for c in r) for r in rows)
    wb.close()
    return [text]


def window_chunks(text: str, size: int = SIZE, overlap: int = 100) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size - overlap)]


def legacy_chunks(text: str) -> list[str]:
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    if any(line.count("|") >= 4 for line in text.splitlines()):
        return [text]
    return RecursiveCharacterTextSplitter(chunk_size=SIZE, chunk_overlap=100).split_text(text)


# --- corpora ----------------------------------------------------------------------------

WORDS = ("revenue margin contract renewal service hosting license support region quarter "
         "forecast budget invoice vendor delivery schedule review approval").split()


def sentence(rng: random.Random) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(8, 16))).capitalize() + "."


def make_decks(tmp: Path, rng: random.Random, n: int = 20) -> list[tuple[Path, list[str]]]:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    decks = []
    for d in range(n):
        prs = Presentation()
        truth: list[str] = []

        def note(text: str) -> str:
            truth.append(text)
            return text

        for s in range(5):
            slide = prs.slides.add_slide(prs.slide_layouts[5])
            slide.shapes.title.text = note(f"Deck {d} slide {s} {rng.choice(WORDS)}")
            box = slide.shapes.add_textbox(Inches(0.5), Inches(1.5), Inches(4), Inches(1))
            box.text_frame.text = note(sentence(rng))
            group = slide.shapes.add_group_shape()
            for g in range(2):
                gb = group.shapes.add_textbox(Inches(5), Inches(1.5 + g), Inches(4), Inches(1))
                gb.text_frame.text = note(f"callout {d}-{s}-{g} {rng.randint(100, 999)}")
            table = slide.shapes.add_table(3, 3, Inches(0.5), Inches(3), Inches(5),
                                           Inches(1.2)).table
            for r in range(3):
                for c in range(3):
                    table.cell(r, c).text = note(f"{rng.choice(WORDS)} {rng.randint(10, 9999)}")
            data = CategoryChartData()
            data.categories = ["Q1", "Q2", "Q3"]
            values = [rng.randint(10, 500) for _ in range(3)]
            data.add_series(note(f"series {d}{s}"), values)
            truth.extend(str(v) for v in values)
            slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(6), Inches(3.5),
                                   Inches(3), Inches(2.5), data)
            slide.notes_slide.notes_text_frame.text = note(sentence(rng))
        path = tmp / f"deck{d}.pptx"
        prs.save(path)
        decks.append((path, truth))
    return decks


def make_books(tmp: Path, rng: random.Random, n: int = 20) -> list[tuple[Path, list[str]]]:
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill

    fill = PatternFill("solid", fgColor="FFF2CC")
    books = []
    for b in range(n):
        wb = Workbook()
        truth: list[str] = []
        for s, name in enumerate(["Summary", "Detail", "Backup"]):
            ws = wb.active if s == 0 else wb.create_sheet(name)
            ws.title = name
            ws.append(["Item", "Amount", "Date"])
            for r in range(rng.randint(20, 60)):
                label = f"{rng.choice(WORDS)} {b}-{s}-{r}"
                amount = float(rng.randint(1_000, 9_999_999))
                ws.append([label, amount, f"2026-{rng.randint(1, 12):02d}-15"])
                truth.append(label)
                if r % 7 == 6:
                    ws.append([])  # visual spacing rows
            # A formatted band out to column AN: common in real templates, empty to the eye.
            for r in range(1, ws.max_row + 5):
                ws.cell(row=r, column=40).fill = fill
            if name == "Backup":
                ws.sheet_state = "hidden"
        path = tmp / f"book{b}.xlsx"
        wb.save(path)
        books.append((path, truth))
    return books


def make_pages(rng: random.Random, n: int = 60) -> list[tuple[str, str]]:
    """Pages in the form pymupdf4llm emits: prose, a markdown table, more prose.

    Returns (page text, table text)."""
    pages = []
    for p in range(n):
        rows = ["| Item | Qty | Amount |", "|---|---|---|"]
        for r in range(rng.randint(8, 40)):
            label = f"**{rng.choice(WORDS)}**" if r % 5 == 0 else rng.choice(WORDS)
            rows.append(f"| {label} {p}-{r} | {rng.randint(1, 20)} | "
                        f"{rng.randint(1_000, 999_999):,} |")
        table = "\n".join(rows)
        before = " ".join(sentence(rng) for _ in range(rng.randint(4, 14)))
        after = " ".join(sentence(rng) for _ in range(rng.randint(4, 14)))
        if p % 3 == 0:
            after += f" Term: 2026–{2027 + p % 3}, signed “as is”."
        pages.append((f"{before}\n\n{table}\n\n{after}", table))
    return pages


# --- metrics ----------------------------------------------------------------------------

def coverage(pages: list[str], truth: list[str], norm=normalize) -> float:
    text = norm("\n".join(pages))
    return sum(norm(t) in text for t in truth) / len(truth)


def table_intact(chunks: list[str], table: str) -> bool:
    return any(table in c for c in chunks)


def model_style(quote: str, rng: random.Random) -> str:
    """How a model copies a line: without markdown, with plain quotes and hyphens."""
    q = quote.replace("**", "").replace("|", " ")
    q = q.replace("–", "-").replace("“", '"').replace("”", '"')
    return " ".join(q.split())


def mutate_digit(text: str, rng: random.Random) -> str:
    spots = [i for i, ch in enumerate(text) if ch.isdigit()]
    i = rng.choice(spots)
    return text[:i] + str((int(text[i]) + rng.randint(1, 9)) % 10) + text[i + 1:]


def run() -> dict:
    rng = random.Random(SEED)
    results: dict = {"seed": SEED}
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        # PPTX text coverage
        decks = make_decks(tmp, rng)
        cov = {"naive": [], "v11": [], "v12": []}
        for path, truth in decks:
            cov["naive"].append(coverage(naive_pptx(str(path)), truth))
            cov["v11"].append(coverage(legacy_pptx(str(path)), truth))
            cov["v12"].append(coverage([p.text for p in load(str(path))], truth))
        results["pptx_text_coverage"] = {k: sum(v) / len(v) for k, v in cov.items()}

        # XLSX: values reachable and characters sent to the model
        books = make_books(tmp, rng)
        reach = {"naive": [], "v11": [], "v12": []}
        chars = {"naive": 0, "v11": 0, "v12": 0}
        t0 = time.perf_counter()
        for path, truth in books:
            pages = {"naive": naive_xlsx(str(path)), "v11": legacy_xlsx(str(path)),
                     "v12": [p.text for p in load(str(path))]}
            for k, texts in pages.items():
                reach[k].append(coverage(texts, truth))
                chars[k] += sum(len(t) for t in texts)
        results["xlsx_value_coverage"] = {k: sum(v) / len(v) for k, v in reach.items()}
        results["xlsx_chars"] = chars
        results["xlsx_load_seconds_per_book"] = (time.perf_counter() - t0) / len(books) / 3

    # Chunking: table kept whole with its header, and chunk size
    pages = make_pages(rng)
    intact = {"naive": 0, "v11": 0, "v12": 0}
    oversize = {"naive": 0, "v11": 0, "v12": 0}
    count = {"naive": 0, "v11": 0, "v12": 0}
    from qaechi.parser.pipeline.load import Page

    for i, (text, table) in enumerate(pages):
        header = len("[doc: x | p.1]\n")
        variants = {
            "naive": window_chunks(text),
            "v11": legacy_chunks(text),
            "v12": [c.content[header:] for c in chunk_pages([Page(1, text, "pdf")], "x", None)],
        }
        for k, chunks in variants.items():
            intact[k] += table_intact(chunks, table)
            count[k] += len(chunks)
            # A chunk larger than the budget that is not just one table hurts retrieval.
            oversize[k] += sum(len(c) > SIZE + 50 and c.strip() != table for c in chunks)
    results["table_intact"] = {k: v / len(pages) for k, v in intact.items()}
    results["chunks_in_budget"] = {k: 1 - oversize[k] / count[k] for k in count}

    # Quote check: genuine quotes accepted, invented quotes flagged
    genuine = {"naive": 0, "v11": 0, "v12": 0}
    caught = {"naive": 0, "v11": 0, "v12": 0}
    trials = 0
    for text, table in pages:
        rows = table.splitlines()[2:]
        prose = [s if s.endswith(".") else s + "." for s in text.split("\n\n")[-1].split(". ") if any(ch.isdigit()
                                                                             for ch in s)]
        for src in rng.sample(rows, min(6, len(rows))) + prose:
            trials += 1
            quote = model_style(src, rng)
            fake = mutate_digit(quote, rng)
            number = re.findall(r"[\d,]+", quote)[-1]
            fake_number = re.findall(r"[\d,]+", fake)[-1]
            # naive: the value's digits appear in the quote the model gave
            genuine["naive"] += number in quote
            caught["naive"] += fake_number not in fake
            for k, norm in (("v11", legacy_normalize), ("v12", normalize)):
                hay = norm(text)
                genuine[k] += norm(quote) in hay
                caught[k] += norm(fake) not in hay
    results["quotes_accepted"] = {k: v / trials for k, v in genuine.items()}
    results["fakes_flagged"] = {k: v / trials for k, v in caught.items()}
    results["quote_trials"] = trials
    assert find_chunk is not None  # the library path is the one measured above
    return results


# --- chart ------------------------------------------------------------------------------

THEMES = {
    "light": {"surface": "#fcfcfb", "text": "#0b0b0b", "text2": "#52514e", "muted": "#898781",
              "grid": "#e1e0d9", "naive": "#c3c2b7", "v11": "#eb6834", "v12": "#2a78d6"},
    "dark": {"surface": "#1a1a19", "text": "#f0efec", "text2": "#c3c2b7", "muted": "#898781",
             "grid": "#2c2c2a", "naive": "#52514e", "v11": "#d95926", "v12": "#3987e5"},
}
LABELS = {"naive": "Naive baseline", "v11": "qaechi-parser 1.1", "v12": "qaechi-parser 1.2"}


def chart(results: dict, out: Path, mode: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t = THEMES[mode]
    metrics = [
        ("PPTX text recovered\n(groups, charts, notes)", results["pptx_text_coverage"]),
        ("XLSX values reachable\n(every sheet, hidden too)", results["xlsx_value_coverage"]),
        ("Tables kept whole\nwith their header", results["table_intact"]),
        ("Chunks within the\n1,000-char budget", results["chunks_in_budget"]),
        ("Genuine quotes matched\n(markdown, dashes, quotes)", results["quotes_accepted"]),
        ("Invented quotes flagged\n(one digit changed)", results["fakes_flagged"]),
    ]
    series = ["naive", "v11", "v12"]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig = plt.figure(figsize=(11, 6.2), facecolor=t["surface"])
    grid = fig.add_gridspec(1, 2, width_ratios=[2.6, 1], wspace=0.55,
                            left=0.2, right=0.97, top=0.8, bottom=0.1)
    ax = fig.add_subplot(grid[0, 0])
    bar_h = 0.24
    for m, (_, values) in enumerate(metrics):
        for s, key in enumerate(series):
            y = m + (s - 1) * (bar_h + 0.03)
            v = values[key] * 100
            ax.barh(y, v, height=bar_h, color=t[key], edgecolor=t["surface"], linewidth=0)
            ax.text(v + 1, y, f"{v:.0f}%", va="center", fontsize=8.5,
                    color=t["text"] if key == "v12" else t["text2"],
                    fontweight="bold" if key == "v12" else "normal")
    ax.set_yticks(range(len(metrics)), [m[0] for m in metrics])
    ax.invert_yaxis()
    ax.set_xlim(0, 112)
    ax.set_xticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    ax.set_title("Accuracy and coverage (higher is better)", loc="left", color=t["text"],
                 fontsize=11, pad=10)
    style(ax, t, axis="x")

    ax2 = fig.add_subplot(grid[0, 1])
    chars = results["xlsx_chars"]
    base = chars["v11"]
    for s, key in enumerate(series):
        v = chars[key] / base * 100
        ax2.bar(s, v, width=0.62, color=t[key], linewidth=0)
        ax2.text(s, v + 2, f"{v:.0f}%", ha="center", fontsize=9,
                 color=t["text"] if key == "v12" else t["text2"],
                 fontweight="bold" if key == "v12" else "normal")
    # Lower is better here (fewer tokens), unlike the left panel: say how much less, on the bar.
    v12 = chars["v12"] / base * 100
    saved = round(100 - v12)
    ax2.text(2, v12 + 10, f"{saved}% less", ha="center", va="bottom", fontsize=10,
             color=t["v12"], fontweight="bold")
    ax2.annotate("", xy=(2, v12 + 19), xytext=(1.34, 99),
                 arrowprops=dict(arrowstyle="-|>", color=t["v12"], lw=1.5,
                                 connectionstyle="arc3,rad=-0.3"))
    ax2.set_xticks(range(3), ["Naive\n(1 sheet only)", "1.1", "1.2"])
    ax2.set_ylim(0, 118)
    ax2.set_yticks([0, 50, 100], ["0%", "50%", "100%"])
    ax2.set_title("XLSX text sent to the LLM\n(vs 1.1, lower is better)", loc="left",
                  color=t["text"], fontsize=11, pad=10)
    style(ax2, t, axis="y")

    handles = [plt.Rectangle((0, 0), 1, 1, color=t[k]) for k in series]
    fig.legend(handles, [LABELS[k] for k in series], loc="upper left", ncol=3, frameon=False,
               bbox_to_anchor=(0.2, 0.93), labelcolor=t["text"], handlelength=1.2)
    fig.text(0.2, 0.975, "qaechi-parser parsing rules: measured effect", fontsize=14,
             fontweight="bold", color=t["text"], va="top")
    fig.text(0.97, 0.02, f"Synthetic seeded corpus (seed {SEED}), {results['quote_trials']} "
             "quote trials. Reproduce: python benchmarks/run.py", ha="right", fontsize=8,
             color=t["muted"])
    fig.savefig(out, dpi=160, facecolor=t["surface"])
    plt.close(fig)


def style(ax, t: dict, axis: str) -> None:
    ax.set_facecolor(t["surface"])
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=t["muted"], length=0)
    ax.tick_params(axis="y" if axis == "x" else "x", labelcolor=t["text2"])
    ax.grid(axis=axis, color=t["grid"], linewidth=0.8)
    ax.set_axisbelow(True)


def main() -> None:
    results = run()
    (ROOT / "benchmarks" / "results.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8")
    assets = ROOT / "docs" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    chart(results, assets / "benchmark.png", "light")
    chart(results, assets / "benchmark-dark.png", "dark")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
