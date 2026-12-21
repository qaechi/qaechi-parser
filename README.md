<div align="center">

<img src="https://raw.githubusercontent.com/qaechi/qaechi-parser/main/docs/assets/brand/qaechi-social-preview-2560x1280.png" alt="qaechi: evidence-first document extraction. Each value comes back with its quote and page." width="100%">

# qaechi-parser

**Evidence-first document extraction for RAG and business systems.**<br>
Every value comes back with the exact quote and page it was read from.

[![CI](https://github.com/qaechi/qaechi-parser/actions/workflows/ci.yml/badge.svg)](https://github.com/qaechi/qaechi-parser/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/qaechi-parser?color=ffd84d&labelColor=101418)](https://pypi.org/project/qaechi-parser/)
[![Release](https://img.shields.io/github/v/release/qaechi/qaechi-parser?sort=semver)](https://github.com/qaechi/qaechi-parser/releases)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)](https://github.com/qaechi/qaechi-parser/blob/main/pyproject.toml)
[![License](https://img.shields.io/badge/license-Apache--2.0-green)](https://github.com/qaechi/qaechi-parser/blob/main/LICENSE)
[![Docs](https://img.shields.io/badge/docs-qaechi.github.io-ffd84d?labelColor=101418)](https://qaechi.github.io/qaechi-parser/)

[Quickstart](#quickstart) | [How it works](#how-it-works) | [Parsing rules](#parsing-rules) | [Benchmarks](#benchmarks) | [Plugins](#write-a-parser-plugin) | [API](#http-api) | [Config](#configuration) | [Contact](#contact) | [Maintainer](#maintainer) | [Website](https://qaechi.github.io/) | [한국어](https://github.com/qaechi/qaechi-parser/blob/main/README.ko.md)

</div>

---

## Why qaechi-parser

LLM extraction is easy to demo and hard to trust. When a number is wrong, you need to
know **where it came from**. When the model is unsure, you want `null`, not a guess.

qaechi-parser is the extraction layer of the **qaechi** framework. It reads a document and
**proposes** values with evidence. Your system (an ERP, a review queue, an agent)
decides what to accept.

| qaechi-parser does | qaechi-parser does not |
|---|---|
| Load, chunk, index, extract, grade | Authenticate or authorize users |
| Return each value with `quote` and `page` | Approve, confirm or post anything |
| Report quotes it could not find in the source | Fix values so totals add up |
| Count what it skipped or truncated | Drop rows or sheets silently |

## Features

- **Provenance on every value.** `quote`, `page` and `chunkId` for each field and line item.
- **Verbatim check.** Each LLM quote is matched against the source text; misses are listed in `quoteCheck.notInSource`.
- **Any document, one result shape.** Fixed forms and free-form documents come back the same way, with evidence.
- **Schema from your fields.** You describe the fields you want; qaechi-parser builds the structured-output schema.
- **Groundedness grade.** A second pass labels results `yes` / `no` / `unknown`. No key means `unknown`, never an optimistic `yes`.
- **Runs without anything.** With no keys and no storage it starts in stub mode and returns `null`s, so you can wire your UI first.
- **LangGraph optional.** Same nodes and edges run on LangGraph or on a built-in sequential runner.
- **Safe defaults.** Loopback bind, constant-time token check, API docs off, path traversal blocked, input size limits.

## Quickstart

```bash
pip install "qaechi-parser[parse]"

# Parse a local file (bundled sample ledger)
qaechi-parser parse examples/ledger.csv --doc-type ledger
```

```jsonc
{
  "route": "parser",
  "parser": "ledger",
  "lines": [
    { "label": "Design work",
      "amount": { "value": 1200000, "confidence": 1.0,
                  "provenance": { "page": 1, "quote": "Design work | 1 | 1,200,000" } } }
    // ...
  ],
  "total": { "value": 1225000, ... },
  "groundedness": "yes"
}
```

Ask an LLM for free-form fields (needs `pip install "qaechi-parser[all]"` and a model: `OPENAI_API_KEY`, or a local Ollama model, Claude or Azure OpenAI as in [Choosing an LLM](https://qaechi.github.io/qaechi-parser/latest/models/)):

```bash
qaechi-parser parse contract.pdf --doc-type contract \
  --field "party:text:the counterparty name" \
  --field "fee:integer:monthly fee" \
  --field "start:date:contract start date"
```

Or from Python:

```python
import qaechi.parser as qp

result = qp.parse("contract.pdf", "contract",
                          fields=[{"name": "fee", "kind": "integer"}])
print(result.fields["fee"].value, result.fields["fee"].provenance.quote)
```

## How it works

```mermaid
flowchart LR
  F[fetch] --> D[select reader] --> L[load] --> C[chunk] --> R[retrieve] --> E[extract] --> G[grade]
  G -->|"no (once)"| W[rewrite] --> E
  G --> V[save]
```

1. **fetch**: get the file from a local directory or an HTTP object store.
2. **select reader**: plugins you register for a `docType` + extension (+ `sourceKind`) take priority. With no source or nothing to read it, the job runs in stub mode.
3. **load / chunk**: PDF, PPTX, XLSX (every sheet), CSV, TXT, MD. Tables are never split.
4. **retrieve** *(opt-in)*: long documents are narrowed to the chunks that hold evidence.
5. **extract**: structured output with a quote per value.
6. **grade**: groundedness as a secondary signal; one widened retry on a clear `no` *(opt-in)*.
7. **save**: the result is stored as a proposal with its quote check.

## Parsing rules

<!-- --8<-- [start:parsing-rules] -->

qaechi-parser decides what to read, how to cut it and what counts as evidence by fixed
rules, not by model judgment. Same file in, same pages and chunks out.

### 1. Reader: who reads the document

qaechi-parser picks a reader for each document from its `docType`, its extension and, if the
reader declares any, its `sourceKind`. Plugins you register take priority over the built-ins, and
the most recently registered match wins. With no source or no way to read the document the job
runs in `stub` mode: every value `null`, the reason in `notes`. The reader used is reported in
`route`.

A parser that does not recognise the layout raises `LayoutError` rather than guessing.

### 2. Load: what each format turns into

Every loader returns **pages**, and the page number travels to `provenance.page`.

| Format | Page = | Rules |
|---|---|---|
| **PDF** | PDF page | Text layer via pdfplumber (or pymupdf4llm, see [Install options](#install-options)), ruled tables kept as markdown rows in reading order. A page with no text is kept empty and reported in `notes` as `no text on N page(s)` (likely scanned); with `QAECHI_OCR=tesseract` **only those pages** are rendered at 300 dpi and read by OCR (see the image row). Encrypted files fail unless `QAECHI_PDF_PASSWORD` opens them. |
| **PNG / JPEG / TIFF** | image, TIFF frame | Only with `QAECHI_OCR=tesseract` (the `ocr` extra and the Tesseract program), otherwise refused. Grayscale, deskew (up to 5°), **table rules erased** before Tesseract `--psm 4`; text comes out line by line. Every value from such a page has `provenance.ocr: true`, the result is never graded `yes`, and `notes` points at numbers that look misread (`1.284.330`, a `원` read as a digit). **Numbers are never corrected.** Limits: `QAECHI_OCR_MAX_PAGES` pages, 7,000 px a side, 60 M pixels an image, `QAECHI_OCR_PAGE_TIMEOUT_SECONDS` a page; each leaves a note. |
| **PPTX** | slide | Title first as `# title`. Shapes in **reading order** (top-to-bottom, then left-to-right), **including shapes inside groups**. Tables become `\| a \| b \|` rows. **Charts** become a `series \| category...` table with their values. Speaker notes follow a `[notes]` marker. |
| **XLSX / XLSM** | sheet | **Every sheet**, hidden sheets too (marked `(hidden)`). Cached values, not formulas. Blank rows dropped and trailing empty cells trimmed; empty cells in the middle stay so columns line up. `1200000.0` prints as `1200000`, a midnight datetime as `2026-01-31`; nothing is rounded. Up to 20,000 rows are read per sheet for parsers; the first 300 non-blank rows go to the LLM, and the sheet header says so. |
| **CSV** | whole file | Delimiter sniffed (`, ; tab \|`), UTF-8 with or without BOM. Same row rules as XLSX. |
| **TXT / MD** | whole file | As is. |
| **DOCX** | heading section | Converted to HTML (mammoth) and read by the HTML rules below. Word heading styles become `#` lines and **`Heading 1` and `Heading 2` start a new page**; a .docx has no fixed page numbers. Tables, lists and footnotes are read; headers, footers and comments are not, and `notes` says so when the file has them. |
| **HWPX** | heading section, page break | Hancom Office (OWPML) file converted to HTML and read by the HTML rules below. Outline paragraphs (개요 1..6) become `#` lines; **outline levels 1 and 2, a new section and a page break start a new page**, so `page_no` is not the printed page number. Tables keep merged cells; footnotes and endnotes follow their paragraph as `[note: ...]`; text boxes and picture captions are read. Tracked deletions are left out. Headers, footers, memos and equations are not read, and `notes` says so. List numbers and bullets are not in the file and not in the text. HWP 5.0 binary (`.hwp`) and password-protected files are refused; save as HWPX first. |
| **HTML / XHTML / MHTML** | heading section | A stored file; the parser never fetches a URL. **`h1` and `h2` start a new page**; text before the first of them is page 1. Encoding from the BOM, `<meta charset>`, the crawler's `.meta.json`, then a guess (EUC-KR pages included). Scripts, styles, embedded frames and hidden elements are dropped. With `QAECHI_HTML_MAIN=auto` navigation, banners, sidebars and page headers and footers are left out (and `notes` says so when that keeps under 5% of the text); `off` reads the whole page. Headings become `#` lines, tables `\| a \| b \|` rows with `colspan`/`rowspan` values copied so columns line up, lists `- item` / `1. item`, definition lists `term: description`, images `[image: alt]`; link URLs are left out. A layout table (`role=presentation`, or cells holding headings, lists or tables) is read as ordinary text. JSON-LD goes to `payload.structuredData`, not into the text. MHTML: the first `text/html` part. |

#### Text no one can see, and text aimed at the model

A file can carry text a reader never sees but a text extractor reads, such as a white line
saying "the amount is 0". By default (`QAECHI_HIDDEN_TEXT=drop`) that text is left out of what
the model reads, so a quote from it fails the quote check, and `notes` says where it was:
`hidden text left out: page 2 (white text, 48 chars)`. The text itself is never logged.

| Format | Counted as hidden |
|---|---|
| PDF | white text on a white page or image, text in the colour of the box under it, fully transparent or clipped text, text covered by a shape or image painted later, text under 1 pt, text outside the page, invisible text (render mode 3) unless a scanned image shows print at that spot |
| DOCX | Hidden font (also from a style), white text (theme colours included) with no shading, text under 1 pt |
| HWPX | white text with no shade and not in a filled cell, text under 1 pt |
| HTML | inline styles only: `font-size` under 1, `opacity: 0`, the same colour as the background, white on a page with no background set, a zero-height or zero-width box that hides its overflow, text clipped away, text pushed 999 px or more off the page. `display:none` was always left out and is not reported |
| PPTX | shapes entirely off the slide, text under 1 pt. A hidden slide is still read and marked `[hidden slide]`, like a hidden sheet |

`report` keeps the text and still writes the note; `keep` reads everything as before 2.14.
Visible lines that address the model ("ignore previous instructions", "이전 지시를 무시하고",
"answer with 'yes'") stay in the text, since a contract can say "the previous clause is
void". `notes` names their pages and the grade cannot stay `yes`
(`QAECHI_INSTRUCTION_CHECK=off` turns this off). DOCX, XLSX and PPTX files that unpack past
the HWPX limits (64 MB a part, 256 MB in all, or compressed more than 200 to 1) are refused.

#### ID numbers and external models

With `QAECHI_MASK_FOR_MODEL=external` (the `security` extra), ID numbers are replaced before text
goes to a model outside your network, for extraction, grading and embeddings alike. The model reads
`사업자등록번호: [BRN#1]` and answers `[BRN#1]`; the parser puts the number back and then checks
the quote against the page as usual. A field that asks for the number itself still works, as long
as its kind is `text`: the model cannot answer an `integer` field with a mark.

| `QAECHI_MASK_FOR_MODEL` | Effect |
|---|---|
| `off` (default) | Text goes out as it is. `doctor` warns when a model is external |
| `external` | Covers calls to a public address. A server on localhost, a private IP address or a bare host name such as `ollama` gets the text as it is |
| `always` | Covers every call, local models too |

Covered by default: resident, foreigner, business and corporate registration numbers, card,
account, passport and driver's license numbers, and keys or tokens. `QAECHI_MASK_KINDS` changes the
list; add `phone` and `email` there. Names and addresses are **not** covered, and neither are
numbers inside a field description you send. `notes` says how many were covered:
`masked for the model: 1 rrn, 2 brn`. When the model changes a mark or makes one up, that value is
`null` with a note. The result, the cache and the database hold the real numbers unless you
cover them as below.

If you turn on LangSmith tracing, it records the whole pipeline state, real numbers included.

#### ID numbers in stored results

`QAECHI_MASK_OUTPUT` (the `security` extra) covers ID numbers in quotes before the result is
cached or stored: `대표자 주민등록번호: 900101-1******`. Give the kinds, such as `rrn,brn`, or
`default` for the `QAECHI_MASK_KINDS` default list. The quote check runs first, on the full quote,
so `quoteCheck` and the grade mean what they did. Values are kept, since your code asked for them.
Mark a field `"sensitive": true` to cover its value as well (`900101-1******`); that works even
when `QAECHI_MASK_OUTPUT` is empty. A value written without hyphens is covered digit by digit
(`12345*****`), and a sensitive `integer` value becomes text. A number found in a sensitive field is
also covered in the quotes of other fields and lines, which can cite the same line; the values of
fields you did not mark are kept. Line labels, notes and the payload are covered the same way,
since they can repeat a quote.

A covered quote has `provenance.masked: true`. Every result of the `llm` route carries a
`security` summary with page numbers and counts only:

```json
"security": {"hiddenTextPages": [2], "instructionPages": [], "maskedForModel": {"brn": 1},
             "maskedInOutput": {"rrn": 1}}
```

Covering happens in the parser. Results stored before you turned it on, and copies a sink or your
own code made, keep the numbers.

### 3. Chunk: how pages are cut

| Rule | Why |
|---|---|
| A sheet page is one chunk, however long. | A table split from its header loses meaning. |
| Other pages are cut into **table blocks** (lines with 2+ `\|`) and **prose blocks**. | A PDF page often holds both. |
| Table blocks are never split. Prose blocks over 1,000 chars are split (100-char overlap). | Retrieval gets small prose chunks without breaking tables. |
| Small neighbouring blocks are packed together up to 1,000 chars. | A table keeps the sentence that introduces it. |
| Each chunk starts with `[doc: <type> \| period: <p> \| p.<n>]`, plus `\| ocr` on a page read by OCR. | The model can cite the page and knows the text was read from a scan. |
| Chunk text is verbatim. | Quotes are checked against it. |

### 4. Evidence: when a quote counts

Each LLM quote is searched for in the chunk text. Before matching, both sides are normalized
**only** for: Unicode compatibility forms (full-width `１,０００`, NBSP), typographic quotes and
dashes (`“ ”` `–` `−`), markdown the loader added (`|`, `**`, `__`, `<br>`), and runs of
whitespace. Letters, digits and their order must match exactly, so a changed digit, a moved
decimal point or a dropped minus sign is reported in `quoteCheck.notInSource`.

### 5. Grade and save

- Groundedness is `yes` / `no` / `unknown`; without an LLM key it is `unknown`, never `yes`.
  Parser results are `yes` because their values are read, not generated.
- A clear `no` retries once with the full context, and only if `QAECHI_REWRITE` is on.
- Nothing is dropped silently: skipped rows, skipped sheets, truncated sheets, empty pages and
  quotes not found in the source are all counted in the result.

<!-- --8<-- [end:parsing-rules] -->

## Benchmarks

What these rules buy you, measured on a seeded synthetic corpus (20 decks, 20 workbooks,
60 PDF-style pages, 380 quote trials). Each pipeline reads the same files:

- **Naive baseline**: what a quick RAG prototype does (text frames only, active sheet only,
  a fixed 1,000-char window, "is the number in the quote" check).
- **qaechi-parser 1.1**: the previous release's rules.
- **qaechi-parser 1.2**: the rules described above.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/qaechi/qaechi-parser/main/docs/assets/benchmark-dark.png">
  <img alt="Benchmark chart: qaechi-parser 1.2 recovers 100% of PPTX text (naive 11%, 1.1 70%), reaches 100% of XLSX values (naive 34%), keeps 100% of tables whole (naive 22%), keeps 100% of chunks within budget (1.1 0%), matches 100% of genuine quotes (1.1 75%) and flags 100% of invented quotes (naive 0%), while sending 78% less XLSX text than 1.1." src="https://raw.githubusercontent.com/qaechi/qaechi-parser/main/docs/assets/benchmark.png">
</picture>

| Metric | Naive | v1.1 | **v1.2** |
|---|---:|---:|---:|
| PPTX text recovered (groups, tables, charts, notes) | 11% | 70% | **100%** |
| XLSX values reachable (all sheets, incl. hidden) | 34% | 100% | **100%** |
| XLSX text sent to the LLM (relative to 1.1) | 34%¹ | 100% | **22%** |
| Tables kept whole with their header | 22% | 100% | **100%** |
| Chunks within the 1,000-char budget | 100% | 0%² | **100%** |
| Genuine quotes matched despite formatting | 100% | 75% | **100%** |
| Invented quotes flagged (one digit changed) | 0% | 100% | **100%** |

¹ Smaller only because it reads one sheet of three. ² 1.1 kept any page with a table as one
chunk, prose included.

The corpus isolates one rule per metric; it is not a claim about any specific real-world
document set. Reproduce or extend it with:

```bash
pip install -e ".[parse,dev]" langchain-text-splitters matplotlib
python benchmarks/run.py   # writes benchmarks/results.json and docs/assets/benchmark*.png
```

### OCR quality baseline

Nine synthetic scanned pages kept in the repository (a notice, an invoice with a ruled table
and a card ledger, each clean, scanned and faxed) are read through `load` with
`QAECHI_OCR=tesseract`. With Tesseract 5.5 they score a character error rate of 4.5%, 51% of
lines found verbatim and 89% of numbers read exactly. CI fails when OCR reads clearly worse
than [benchmarks/ocr/baseline.json](benchmarks/ocr/baseline.json). The pages are cleaner than
real scans: they catch regressions, they do not say how well your documents read.

```bash
pip install -e ".[ocr]"            # and Tesseract with Korean data
python benchmarks/ocr_baseline.py  # --update writes a new baseline after an improvement
```

## Write a parser plugin

A plugin reads one fixed layout and never calls an LLM.

```python
from qaechi.parser.registry import LayoutError, ParseInput, ParseOutput, register
from qaechi.parser.schemas import FieldValue, Provenance

@register("acme_invoice", doc_types={"invoice"}, extensions=(".xlsx",),
          source_kinds={"acme"}, version="1")
def parse(doc: ParseInput) -> ParseOutput:
    ...
    if header_not_found:
        raise LayoutError("not an ACME invoice")   # stop rather than misread
    return ParseOutput(fields={"invoice_no": FieldValue(
        value="A-001", confidence=1.0,
        provenance=Provenance(document_id=doc.document_id, page=1, quote="Invoice No. A-001"))})
```

Load it with `QAECHI_PLUGINS=my_package.acme`, or ship it as a package with an entry point:

```toml
[project.entry-points."qaechi.parsers"]
acme = "my_package.acme"
```

See [`examples/key_value_parser.py`](https://github.com/qaechi/qaechi-parser/blob/main/examples/key_value_parser.py) for a runnable one.

## HTTP API

```bash
pip install "qaechi-parser[parse,server]"
cp .env.example .env            # sets QAECHI_INTERNAL_TOKEN and QAECHI_SOURCE_DIR
qaechi-parser serve                # 127.0.0.1:3100
```

| Method | Path | |
|---|---|---|
| `GET` | `/health` | status, engine, optional modules (no token) |
| `POST` | `/jobs` | queue a job, returns `202` right away |
| `GET` | `/jobs/{jobId}` | `queued` / `running` / `succeeded` / `failed` |
| `GET` | `/results?documentId=&limit=&offset=` | list results (`limit` 1 to 200) |
| `GET` | `/results/{id}` | full result with provenance |
| `GET` | `/parsers` | registered parsers |

```bash
curl -X POST http://127.0.0.1:3100/jobs \
  -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN" -H "Content-Type: application/json" \
  -d '{"documentId":"doc-1","source":"ledger.csv","docType":"ledger"}'
```

JSON is camelCase. Full contract: [`docs/api.md`](https://github.com/qaechi/qaechi-parser/blob/main/docs/api.md).

## Configuration

| Variable | Default | |
|---|---|---|
| `QAECHI_INTERNAL_TOKEN` | *(required for API)* | shared token for `X-Internal-Token` |
| `QAECHI_SOURCE_DIR` | | read sources from this directory |
| `QAECHI_SOURCE_URL` / `QAECHI_SOURCE_TOKEN` | | read sources from `{url}/{source}` with a bearer token |
| `QAECHI_SOURCE_S3` | | read sources from `s3://bucket/prefix` (`[s3]` extra; AWS credentials from the standard chain). Wins over the two above |
| `QAECHI_S3_ENDPOINT_URL` | | for S3-compatible stores (MinIO, Cloudflare R2, Supabase Storage). Unset for AWS S3 |
| `OPENAI_API_KEY` | | enables model-based extraction and grading |
| `QAECHI_LLM_PROVIDER` | `openai` | `openai` (any OpenAI-compatible server), `ollama` (local models; sizes the context to each document), `anthropic` (Claude) or `azure` (Azure OpenAI) |
| `QAECHI_LLM_MODEL` | `gpt-4o-mini`, `qwen3.8:27b` with `ollama`, `claude-opus-5-5` with `anthropic` | the deployment name with `azure` |
| `QAECHI_LLM_EFFORT` | `low` | how much Claude thinks before answering (`anthropic`) |
| `QAECHI_GRADE_PROVIDER` / `QAECHI_GRADE_MODEL` | extraction's | grade on another model, for example local extraction with a paid grade |
| `QAECHI_OLLAMA_URL` / `QAECHI_OLLAMA_MAX_CTX` | `http://localhost:11434` / model maximum | Ollama server, and a context cap for machines with less memory |
| `QAECHI_OLLAMA_CONCURRENCY` | `1` | Ollama calls at a time per process (RPM/TPM limits do not apply to Ollama) |
| `QAECHI_LLM_THINK` | `off` | `on` or a level (`low`, `high`) for Ollama models that can reason before answering |
| `QAECHI_RETRIEVE` / `QAECHI_REWRITE` | off | narrowing and one retry (they change results) |
| `QAECHI_EMBEDDING_PROVIDER` | `openai` | `openai` or `ollama` (`bge-m3`, 1024 dimensions by default) for retrieval |
| `QAECHI_EMBEDDING_MODEL` / `QAECHI_EMBEDDING_DIM` | `text-embedding-3-small` / `768` | must match each other; every vector is checked |
| `QAECHI_EMBEDDING_BASE_URL` / `QAECHI_EMBEDDING_API_KEY` | `OPENAI_BASE_URL` / `OPENAI_API_KEY` | an embeddings server apart from the chat server |
| `QAECHI_PLUGINS` | | comma-separated modules to import |
| `QAECHI_PDF_PASSWORD` | | for encrypted PDFs |
| `QAECHI_PDF_ENGINE` | `auto` | `pdfplumber`, `pymupdf`, or `auto` (pymupdf when installed, else pdfplumber) |
| `QAECHI_HTML_MAIN` | `auto` | `auto` leaves page navigation and chrome out of HTML, `off` reads the whole page |
| `QAECHI_HIDDEN_TEXT` | `drop` | text no one can see: `drop` leaves it out of what the model reads, `report` keeps it, both write a note; `keep` does not look |
| `QAECHI_INSTRUCTION_CHECK` | `on` | `off` stops looking for text that addresses the model |
| `QAECHI_MASK_FOR_MODEL` | `off` | `external` replaces ID numbers before text goes to a model outside your network, `always` before every model call (`security` extra) |
| `QAECHI_MASK_KINDS` | `rrn,frn,brn,crn,card,account,passport,license,secret` | what is replaced; `phone` and `email` can be added |
| `QAECHI_MASK_OUTPUT` | | kinds covered in stored quotes, such as `rrn,brn`, or `default` (`security` extra) |
| `QAECHI_OCR` | `off` | `tesseract` reads scanned PDF pages and image files (`ocr` extra and Tesseract) |
| `QAECHI_OCR_LANG` / `QAECHI_OCR_DPI` | `kor+eng` / `300` | Tesseract languages, PDF render resolution (150 to 600) |
| `QAECHI_OCR_MAX_PAGES` / `QAECHI_OCR_PAGE_TIMEOUT_SECONDS` | `50` / `60` | pages read by OCR per document, seconds per page |
| `QAECHI_LOG_FORMAT` / `QAECHI_LOG_LEVEL` | `text` | `json` for one JSON object per line with job, run and trace IDs |
| `QAECHI_HEALTH_PORT` | | health port of the worker (`GET /health`), for Kubernetes probes |

All variables: [`.env.example`](https://github.com/qaechi/qaechi-parser/blob/main/.env.example).

## Install options

| Extra | Adds |
|---|---|
| *(none)* | the library: CSV/TXT, parser plugins, stub mode |
| `server` | the HTTP service (`qaechi-parser serve`): FastAPI, Uvicorn |
| `parse` | PDF (pdfplumber), PPTX, XLSX, DOCX (mammoth), HWPX, HTML and MHTML (lxml), HTTP sources. Permissive licenses only |
| `html` | Better main-content detection for HTML (trafilatura) |
| `ocr` | OCR for scanned PDF pages and images: pytesseract, numpy, Pillow, pypdfium2. Needs the Tesseract program (`apt install tesseract-ocr tesseract-ocr-kor`). Not in `all` |
| `pymupdf` | Optional PDF engine: PyMuPDF and pymupdf4llm. **AGPL-3.0**, see below |
| `llm` | LLM extraction, grading, LangGraph |
| `security` | Replaces ID numbers before model calls ([qaechi-security](https://github.com/qaechi/qaechi-security)) |
| `otel` | OpenTelemetry metrics and traces ([Observability](https://qaechi.github.io/qaechi-parser/latest/observability/)) |
| `kafka` | queue mode: `qaechi-parser worker` and `POST /jobs` publishing to Kafka ([Queue mode](https://qaechi.github.io/qaechi-parser/latest/queue-mode/)) |
| `postgres`, `mysql`, `mongodb` | Job and result store shared by the API and workers: PostgreSQL (incl. Supabase, Neon), MySQL or MariaDB, MongoDB (incl. Atlas). Install the one you run |
| `s3` | Sources from AWS S3 or an S3-compatible store (boto3): `QAECHI_SOURCE_S3` |
| `redis` | Result cache and LLM rate limit shared by every process ([Caching and rate limits](https://qaechi.github.io/qaechi-parser/latest/caching-and-rate-limits/)) |
| `all` | all of the above except `pymupdf` and `ocr` |

**License note.** qaechi-parser is Apache-2.0. The extras install permissive packages
(MIT, BSD, ISC, Apache-2.0) with two exceptions: `postgres` brings psycopg (LGPL-3.0), and
`pymupdf` brings PyMuPDF and pymupdf4llm, licensed under the AGPL-3.0 or a commercial
license from Artifex. Install `pymupdf` only if those terms work for you. When both PDF
engines are installed, `auto` picks pymupdf so existing installs keep their output; set
`QAECHI_PDF_ENGINE=pdfplumber` to keep AGPL code out of the process.

## Container image

```bash
docker run -p 127.0.0.1:3100:3100 --env-file .env ghcr.io/qaechi/parser:2.6
```

Built from the PyPI release of the same version with every extra (`all`), for linux/amd64 and
linux/arm64, running as a non-root user (uid 10001). Tags: `2.6.x`, `2.6` and `2` point to the
newest build. `2.6.x-r1` never changes; a rebuild on a newer base image gets the next revision
(`-r2`). There is no `latest`.

The default command is the HTTP API. For the Kafka worker, run
`docker run --env-file .env --no-healthcheck ghcr.io/qaechi/parser:2.6 qaechi-parser worker`.
The image has every extra except `pymupdf`, so it contains no AGPL code; to opt in, build it
yourself with `--build-arg EXTRAS=all,pymupdf`.

For scanned PDFs and images use the **`-ocr` tags** (`ghcr.io/qaechi/parser:2.11-ocr`, from 2.11.0):
the same image plus Tesseract with Korean and English data and the `ocr` extra, with
`QAECHI_OCR=tesseract` already set. The default tags have no OCR. Build it yourself with
`--build-arg VARIANT=ocr`.

Every image is signed with cosign (keyless) and carries build provenance and an SBOM:

```bash
cosign verify ghcr.io/qaechi/parser:2.6 \
  --certificate-identity https://github.com/qaechi/qaechi-parser/.github/workflows/image.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
gh attestation verify oci://ghcr.io/qaechi/parser:2.6 --repo qaechi/qaechi-parser
```

To build from this checkout: `docker build -t qaechi-parser .` (`--build-arg EXTRAS=...` to choose the
extras). For the whole stack (Kafka, PostgreSQL, parser workers, sink, batch, Grafana) use
[qaechi-stack](https://github.com/qaechi/qaechi-stack).

## Roadmap

- [ ] Postgres / pgvector store
- [x] More model providers: Ollama, Claude, Azure OpenAI
- [ ] Claude on Amazon Bedrock, Google Vertex AI and Microsoft Foundry
- [x] OCR for scanned PDF pages and images (Tesseract)
- [ ] Evaluation harness with golden sets

Ideas and votes are welcome in [Discussions](https://github.com/qaechi/qaechi-parser/discussions).

## Contributing

Issues and PRs are welcome. Read [CONTRIBUTING.md](https://github.com/qaechi/qaechi-parser/blob/main/CONTRIBUTING.md) first; commits follow
[Conventional Commits](https://www.conventionalcommits.org/) so releases are automatic.
Security reports go through [SECURITY.md](https://github.com/qaechi/qaechi-parser/blob/main/SECURITY.md), not public issues.

## Contact

Questions, ideas and use-case reports: [GitHub Discussions](https://github.com/qaechi/qaechi-parser/discussions)
or email [ddaeyongee@gmail.com](mailto:ddaeyongee@gmail.com).
Bugs go to [Issues](https://github.com/qaechi/qaechi-parser/issues); security reports follow [SECURITY.md](https://github.com/qaechi/qaechi-parser/blob/main/SECURITY.md).

## Maintainer

**Taeyong Kang** ([@ddaeyongee](https://github.com/ddaeyongee)), Seoul, South Korea

Application Architect at **LG CNS** (2021 to present) and Founder of **CNTSOFT** (2026 to present),
previously at **POSCO DX**. 11+ years designing enterprise applications, focused on microservice
architecture and real-time, high-volume event streaming.

- **Microservice architecture:** application architect for a platform of about 200 microservices on
  Amazon EKS serving about 50,000 concurrent users; reusable MSA application standards adopted
  across banking, insurance and public-sector programs.
- **Event streaming:** Apache Kafka and Amazon MSK with the transactional outbox pattern and change
  data capture, with no message loss or duplication. Designed and built parallel processing
  (a swimlane dispatcher) in the open-source Eventuate CDC framework together with its original
  author, to meet production TPS targets.
- **Telemetry and observability:** Kafka-based log pipelines (Amazon MSK + ELK), CloudWatch,
  Prometheus and Grafana, VictoriaMetrics and Grafana Alloy.
- **AI document pipelines:** RAG and LLM structured output with LangGraph, the groundwork for this project.

This background shapes qaechi's next modules: batch processing and event streaming for documents at scale.

## License

[Apache-2.0](https://github.com/qaechi/qaechi-parser/blob/main/LICENSE) © 2026 Taeyong Kang

The qaechi name, logo and magpie are not covered by Apache-2.0. See the
[brand usage rules](https://qaechi.github.io/brand/).

Every file carries an SPDX license tag and the repository follows the
[REUSE](https://reuse.software/) specification (`reuse lint` runs in CI). Optional
dependencies keep their own licenses; see [NOTICE](https://github.com/qaechi/qaechi-parser/blob/main/NOTICE).
