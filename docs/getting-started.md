---
description: Install qaechi-parser and parse your first document from the CLI, Python or the HTTP API.
---

# Getting started

## Install

=== "Parsers only"

    ```bash
    pip install "qaechi-parser[parse] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7"
    ```

=== "With LLM route"

    ```bash
    pip install "qaechi-parser[all] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7"
    export OPENAI_API_KEY=...
    ```

    Free and local models work too (Ollama, Gemini free tier). See
    [Choosing an LLM](models.md).

## Parse a file

=== "CLI"

    ```bash
    qaechi-parser parse contract.pdf --doc-type contract \
      --field "party:text:the counterparty name" \
      --field "fee:integer:monthly fee"
    ```

=== "Python"

    ```python
    import qaechi.parser as qp

    result = qp.parse("contract.pdf", "contract",
                              fields=[{"name": "fee", "kind": "integer"}])
    print(result.fields["fee"].value, result.fields["fee"].provenance.quote)
    ```

=== "HTTP API"

    ```bash
    pip install "qaechi-parser[parse,server] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7"
    qaechi-parser serve   # 127.0.0.1:3100
    curl -X POST http://127.0.0.1:3100/jobs \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN" -H "Content-Type: application/json" \
      -d '{"documentId":"doc-1","source":"ledger.csv","docType":"ledger"}'
    ```

!!! tip "No keys yet?"
    Without an API key qaechi-parser runs in **stub mode** and returns `null`s,
    so you can wire your UI before the model is configured.

## How it works

One request becomes one **job**. The pipeline picks a route from what it has (a matching
parser, a file, an LLM key), and every route ends in the same `save` step, so the result
always has the same shape.

### Routes

```mermaid
flowchart LR
  CLI(["CLI<br/>qaechi-parser parse"]) --> F
  API(["HTTP<br/>POST /jobs"]) --> Q["job queued<br/>202 + jobId"] --> F
  F["<b>fetch</b><br/>local file or<br/>HTTP object store"] --> D{"parser for<br/>docType + extension?"}
  D -- "yes" --> P["<b>parser route</b><br/>plugin reads the file<br/>0 tokens, confidence 1.0"]
  D -- "no" --> D2{"file found and<br/>LLM key set?"}
  D2 -- "yes" --> LLM["<b>LLM route</b><br/>load, chunk, extract,<br/>grade (below)"]
  D2 -- "no" --> S["<b>stub route</b><br/>every field null<br/>grade unknown"]
  P --> V["<b>save</b><br/>Extraction with<br/>quote + page per value"]
  LLM --> V
  S --> V
  V --> ST[("store<br/>job succeeded")]
  classDef key stroke:#e0b400,stroke-width:2.5px
  classDef decide stroke:#e0b400,stroke-dasharray:4 3
  classDef io stroke-dasharray:2 2
  class P,LLM,V key
  class D,D2 decide
  class CLI,API,Q io
```

### LLM route in detail

```mermaid
flowchart TB
  L["<b>load</b><br/>PDF, PPTX, XLSX, CSV, TXT, MD<br/>every sheet, shape, chart and note"]
  C["<b>chunk</b><br/>within the size budget<br/>a table stays with its header"]
  R["<b>index + retrieve</b><br/>opt-in QAECHI_RETRIEVE: top 6 chunks per field<br/>off: all chunks"]
  E["<b>extract</b><br/>structured output, a quote per value"]
  G["<b>grade</b><br/>yes / no / unknown"]
  GD{"verdict no, QAECHI_REWRITE on<br/>and context left?"}
  W["<b>rewrite</b><br/>widen to all chunks"]
  QC["<b>quote check</b><br/>every quote matched verbatim<br/>misses go to quoteCheck.notInSource"]
  V["<b>save</b>"]
  L --> C --> R --> E --> G --> GD
  GD -- "yes, once" --> W
  W --> E
  GD -- "otherwise" --> QC --> V
  classDef key stroke:#e0b400,stroke-width:2.5px
  classDef decide stroke:#e0b400,stroke-dasharray:4 3
  classDef io stroke-dasharray:2 2
  class E,QC,V key
  class GD decide
```

| Step | What it does | Where it can stop |
|---|---|---|
| **fetch** | Reads a local path or downloads from the HTTP object store, then asks the parser registry for a match on `docType` + extension (+ `sourceKind`). | No source backend, or no parser and no LLM key: **stub route**. |
| **parse** | A registered plugin reads the file itself. No LLM, zero tokens, confidence 1.0. | `LayoutError` when the file does not look as expected. It fails rather than misreads. |
| **load** | Turns the file into pages with anchors: all sheets (hidden too), grouped shapes, chart values, speaker notes. | Pages with no text are listed in `notes`. |
| **chunk** | Cuts pages within the size budget. A table always stays with its header. | |
| **index / retrieve** | *Opt-in (`QAECHI_RETRIEVE`).* Narrows long documents to the top 6 chunks per field. Off: every chunk is sent. | |
| **extract** | Structured output from the fields you asked for. Each value carries a `quote`. | Unsure values come back as `null`. |
| **grade** | A second pass labels the result `yes` / `no` / `unknown`. No key means `unknown`. | |
| **rewrite** | *Opt-in (`QAECHI_REWRITE`).* On a clear `no`, extracts once more with the full context. | At most once, and only if there is context left to add. |
| **save** | Builds the `Extraction`, matches every quote verbatim against the source, stores it and marks the job `succeeded`. | Each step checks the job deadline (`QAECHI_JOB_TIMEOUT_SECONDS`, default 1,800 s); a finished result is always saved. |
