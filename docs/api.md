---
description: "qaechi-parser API reference: the Python parse() call, the HTTP routes, the CLI, result types with quote and page, error codes and environment variables."
---

# API reference

qaechi-parser has three ways in. They share one engine, one set of types and one set of settings,
so a result read from the CLI looks the same as one read over HTTP.

| Surface | Entry point | Install | Use it when |
|---|---|---|---|
| [Python](#python-api) | `qaechi.parser.parse()` | `pip install "qaechi-parser[parse]"` | Your app is in Python and the file is on local disk |
| [HTTP](#http-api) | `qaechi-parser serve`, then `POST /jobs` | `pip install "qaechi-parser[server,parse]"` | Your app is in another language, or files live in a shared store |
| [CLI](#cli) | `qaechi-parser parse FILE` | `pip install "qaechi-parser[parse]"` | Trying a file by hand, scripts, CI |

Add the `llm` extra and `OPENAI_API_KEY` to read free-form documents with a model.
Every extra is listed in the [README](https://github.com/qaechi/qaechi-parser#install-options).

## Conventions

| Topic | Rule |
|---|---|
| Names | JSON keys are camelCase (`documentId`). Python attributes are snake_case (`document_id`). Python models accept both spellings as input |
| Results are proposals | Nothing is final. Your code decides whether to accept a value: see [Gate on the caller side](#gate) |
| `null` values | `null` means no evidence was found. It is never a guess and never zero |
| Auth (HTTP) | Every route except `GET /health` needs the `X-Internal-Token` header |
| Base URL (HTTP) | `http://127.0.0.1:3100` by default (`qaechi-parser serve --host --port`) |
| Stability | Field names and routes follow semantic versioning. New `errorCode` values can appear in a minor release: treat one you do not know as `internal` |

---

## Python API

The package exports `parse` and the types below. Import it as `qp`:

```python
import qaechi.parser as qp
```

| Name | Kind | Description |
|---|---|---|
| [`parse`](#parse) | function | Parse one local file in-process |
| [`Extraction`](#extraction) | model | The result |
| [`FieldValue`](#fieldvalue) | model | One value with confidence and evidence |
| [`Provenance`](#provenance) | model | The quote and page a value was read from |
| [`LineItem`](#lineitem) | model | One line of a table (label and amount) |
| [`FieldSpec`](#fieldspec) | model | A field you ask for |
| [`JobRequest`](#jobrequest) | model | The body of `POST /jobs` |
| `__version__` | str | The installed version, such as `"2.6.1"` |

### parse() {#parse}

```python
qaechi.parser.parse(
    path: str,
    doc_type: str,
    *,
    fields: list[FieldSpec | dict] | None = None,
    lines: bool = False,
    period: str | None = None,
    source_kind: str | None = None,
    document_id: str | None = None,
) -> Extraction
```

Parses a local file in the current process and returns the result. No server, job store or
token is involved, and nothing is saved. A failure raises an exception instead of becoming a
failed job.

**Parameters**

| Name | Type | Default | Required | Description |
|---|---|---|---|---|
| `path` | `str` | | yes | Path to a local file. Read as is: the `QAECHI_SOURCE_*` settings are not used |
| `doc_type` | `str` | | yes | Document type, 1 to 64 characters. A [parser plugin](#parser-plugins) registered for this type and extension reads the file; otherwise the model does |
| `fields` | `list[FieldSpec | dict] | None` | `None` | no | Fields to extract, at most 50. A dict is read as a [`FieldSpec`](#fieldspec). Used by the model route; parsers may ignore it |
| `lines` | `bool` | `False` | no | Also extract line items and a total (model route) |
| `period` | `str | None` | `None` | no | Accounting period such as `"2026-01"`, up to 32 characters. Passed to parsers |
| `source_kind` | `str | None` | `None` | no | Picks between parsers of the same `doc_type`, such as two vendors' invoices. Up to 64 characters |
| `document_id` | `str | None` | new UUID | no | Your ID for the document, up to 200 characters. Copied into every `provenance.documentId` |

**Returns** [`Extraction`](#extraction). `jobId` is `null`.

If nothing can read the file (no parser matches and no model is configured), `parse()` does not
raise: it returns a result with `stub: true`, every value `null`, and the reason in `notes`.

**Raises**

| Exception | When | `errorCode` |
|---|---|---|
| `FileNotFoundError` | `path` is not a file | |
| `pydantic.ValidationError` | An argument breaks a limit above, or a field name or `kind` is invalid | |
| `qaechi.parser.errors.InvalidRequest` | Model route with no `fields` and `lines=False`: nothing to extract | `invalid_request` |
| `qaechi.parser.errors.UnsupportedFormat` | No reader for the extension, or an encrypted PDF without `QAECHI_PDF_PASSWORD` | `unsupported_format` |
| `qaechi.parser.registry.LayoutError` | A parser found a layout it does not expect | `unsupported_format` |
| `qaechi.parser.llm.InputTooLarge` | The text is over `QAECHI_LLM_MAX_INPUT_CHARS` or the chunks over `QAECHI_EMBED_MAX_CHUNKS` | `source_too_large` |
| `qaechi.parser.pipeline.graph.JobTimeout` | The run passed `QAECHI_JOB_TIMEOUT_SECONDS` | `timeout` |
| `ImportError` | The format needs an extra that is not installed, such as PDF without `[parse]` | |
| Model provider errors | The model API failed or kept refusing calls | `upstream_error`, `rate_limited` |

[`error_code(exc)`](#error-code-function) gives the same code the HTTP service would report.

**Example**

=== "Code"

    ```python
    import qaechi.parser as qp

    # The bundled sample: a ledger read by the built-in ledger parser, no model needed.
    result = qp.parse("examples/ledger.csv", "ledger", document_id="ledger-2026-11")

    for line in result.lines:
        print(line.label, line.amount.value, line.amount.provenance.quote)
    print("total", result.total.value)
    ```

=== "Output"

    ```text
    Design work 1200000 Design work | 1 | 1,200,000
    Hosting 30000 Hosting | 12 | 30000
    Refund -5000 Refund | 1 | (5000)
    total 1225000
    ```

=== "With a model"

    ```python
    import qaechi.parser as qp

    # Needs: pip install "qaechi-parser[all]" and OPENAI_API_KEY
    result = qp.parse(
        "contract.pdf", "contract",
        fields=[
            {"name": "party", "kind": "text", "description": "the counterparty name"},
            {"name": "fee", "kind": "integer", "description": "monthly fee"},
        ],
    )
    fee = result.fields["fee"]
    print(fee.value, fee.provenance.page, fee.provenance.quote)
    ```

### error_code() {#error-code-function}

```python
qaechi.parser.errors.error_code(exc: BaseException) -> str
```

Classifies an exception as one of the [error codes](#error-codes). It follows the exception chain
(`__cause__`, `__context__`) and returns `internal` when nothing matches.

| Name | Type | Default | Required | Description |
|---|---|---|---|---|
| `exc` | `BaseException` | | yes | The exception to classify |

**Returns** `str`, one of `qaechi.parser.errors.ERROR_CODES`. **Raises** nothing.

```python
from qaechi.parser.errors import UnsupportedFormat, error_code

print(error_code(UnsupportedFormat("encrypted PDF")))   # unsupported_format
print(error_code(FileNotFoundError("a.pdf")))           # internal

# Around parse(): decide whether a retry can help.
# try:
#     result = qp.parse(path, doc_type, fields=fields)
# except Exception as exc:
#     code = error_code(exc)
```

### Evidence checks {#evidence}

`qaechi.parser.evidence` holds the checks behind a result, for programs that look at results
afterwards. A stored result has quotes, not the document, so these read the document again.

| Function | Returns | Description |
|---|---|---|
| `read_pages(path)` | `list[Page]` | The pages extraction would read, with the same settings (`page_no`, `text`) |
| `quote_in_source(quote, pages)` | `bool` | Is the quote on one of the pages |
| `value_in_quote(value, quote, kind)` | `bool | None` | Is the value what its quote says. `None` when the quote cannot tell |
| `fence(text)` | `str` | Wraps document text for a prompt, so that it reads as data |
| `ask_model(schema, system, user)` | `schema` | One call to the [grade model](#model), with the rate limit, the input limit and ID number masking |

```python
from qaechi.parser.evidence import quote_in_source, read_pages, value_in_quote

pages = read_pages("quote.pdf")
quote_in_source("합계 1,320,000원", pages)                    # True when the page has it
value_in_quote(1320000, "합계 1,320,000원", "integer")        # True
```

### Parser plugins

A parser reads one fixed layout directly and never calls a model. Its values get
`route: "parser"` and `groundedness: "yes"`.

```python
qaechi.parser.registry.register(
    name: str,
    *,
    doc_types: set[str],
    extensions: tuple[str, ...],
    version: str = "1",
    source_kinds: set[str] = frozenset(),
) -> Callable[[ParserFn], ParserFn]
```

| Name | Type | Default | Required | Description |
|---|---|---|---|---|
| `name` | `str` | | yes | Unique parser name. Registering the same name again replaces it |
| `doc_types` | `set[str]` | | yes | Document types it reads |
| `extensions` | `tuple[str, ...]` | | yes | File extensions it reads, such as `(".xlsx",)`. Case-insensitive |
| `version` | `str` | `"1"` | no | Shown as `parserVersion: "{name}-{version}"` and in `GET /parsers` |
| `source_kinds` | `set[str]` | empty | no | Only match these `sourceKind` values. Empty matches any |

The decorated function takes a `ParseInput` and returns a `ParseOutput`
(both in `qaechi.parser.registry`). Raise `LayoutError` when the file is not what you expect.

| `ParseInput` | Type | | `ParseOutput` | Type |
|---|---|---|---|---|
| `path` | `str` | | `fields` | `dict[str, FieldValue]` |
| `document_id` | `str` | | `lines` | `list[LineItem]` |
| `doc_type` | `str` | | `total` | `FieldValue | None` |
| `period` | `str | None` | | `notes` | `list[str]` |
| `source_kind` | `str | None` | | `payload` | `dict[str, Any]` |
| `fields` | `tuple[FieldSpec, ...]` | | | |

```python
from qaechi.parser.registry import LayoutError, ParseInput, ParseOutput, register
from qaechi.parser.schemas import FieldValue, Provenance

@register("acme_invoice", doc_types={"invoice"}, extensions=(".xlsx",), source_kinds={"acme"})
def parse(doc: ParseInput) -> ParseOutput:
    header_found = True  # read doc.path here
    if not header_found:
        raise LayoutError("not an ACME invoice")   # stop rather than misread
    return ParseOutput(fields={"invoice_no": FieldValue(
        value="A-001", confidence=1.0,
        provenance=Provenance(document_id=doc.document_id, page=1, quote="Invoice No. A-001"))})
```

Plugins load from the built-ins, from the modules in `QAECHI_PLUGINS`, and from the
`qaechi.parsers` entry point group. When several match, the one registered last wins.

```toml
[project.entry-points."qaechi.parsers"]
acme = "my_package.acme"
```

A runnable plugin: [`examples/key_value_parser.py`](https://github.com/qaechi/qaechi-parser/blob/main/examples/key_value_parser.py).

---

## HTTP API

Start the service with `qaechi-parser serve`. Parsing takes from seconds to minutes, so the
service works with jobs: submit one, poll it, then read the result.

```mermaid
sequenceDiagram
  participant App as Your app
  participant Q as qaechi-parser
  App->>Q: POST /jobs
  Q-->>App: 202 Job {status: queued}
  loop until succeeded or failed
    App->>Q: GET /jobs/{jobId}
  end
  App->>Q: GET /results/{resultId}
  Q-->>App: Extraction
```

| Method | Path | Token | Returns |
|---|---|---|---|
| <span class="qaechi-verb qaechi-verb--post">POST</span> | [`/jobs`](#post-jobs) | yes | `202` [`Job`](#job) |
| <span class="qaechi-verb">GET</span> | [`/jobs/{jobId}`](#get-job) | yes | [`Job`](#job) |
| <span class="qaechi-verb">GET</span> | [`/results`](#get-results) | yes | [`ExtractionList`](#extractionlist) |
| <span class="qaechi-verb">GET</span> | [`/results/{resultId}`](#get-result) | yes | [`Extraction`](#extraction) |
| <span class="qaechi-verb">GET</span> | [`/parsers`](#get-parsers) | yes | list of [`ParserInfo`](#parserinfo) |
| <span class="qaechi-verb">GET</span> | [`/health`](#get-health) | no | service status |
| <span class="qaechi-verb">GET</span> | `/docs`, `/openapi.json` | no | Swagger UI and schema, only with `QAECHI_API_DOCS=on` |

### Authentication

Send the service's `QAECHI_INTERNAL_TOKEN` in the `X-Internal-Token` header. The token is a second
line of defense: bind the service to `127.0.0.1` or a private network so browsers cannot reach it.

| Header | Required | Description |
|---|---|---|
| `X-Internal-Token` | yes, except `/health` | Shared secret, compared in constant time |
| `Content-Type: application/json` | for `POST /jobs` | |

Errors come back as `{"detail": "..."}`. A `422` has a list of problems in `detail`.
All status codes: [HTTP status codes](#http-status-codes).

### POST /jobs {#post-jobs}

```http
POST /jobs
```

Creates a parse job and returns at once with `202`. By default the job runs in the same process;
with `QAECHI_QUEUE=kafka` it goes to a Kafka topic for the workers ([Queue mode](queue-mode.md)).

**Request body** [`JobRequest`](#jobrequest)

| Name | Type | Default | Required | Description |
|---|---|---|---|---|
| `documentId` | string | | yes | Your ID for the document, 1 to 200 characters |
| `source` | string | | yes | Where the file is, 1 to 1000 characters: a path under `QAECHI_SOURCE_DIR`, or a key under `QAECHI_SOURCE_URL` or `QAECHI_SOURCE_S3`. You send a name, not bytes |
| `docType` | string | | yes | Document type, 1 to 64 characters |
| `fields` | [`FieldSpec`](#fieldspec)[] | `[]` | no | Fields to extract, at most 50 |
| `lines` | boolean | `false` | no | Also extract line items and a total |
| `period` | string | `null` | no | Accounting period, up to 32 characters |
| `sourceKind` | string | `null` | no | Picks between parsers of the same `docType`, up to 64 characters |
| `requestedBy` | string | `null` | no | Who asked, for audit logs only. Up to 200 characters |
| `sourceUrl` | string | `null` | no | Where the source was published, returned in the result for links. Never fetched. Up to 2000 characters |

**Returns** `202` with a [`Job`](#job) in status `queued`.

**Errors** `401` bad token · `422` invalid body · `500` no token configured ·
`503` queue mode and Kafka unavailable (the job is saved as `failed`).
A `source` that does not exist or leaves the source folder (`..`) is accepted here and the job
then fails with `source_not_found` or `invalid_request`.

=== "curl"

    ```bash
    curl -s -X POST http://127.0.0.1:3100/jobs \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN" \
      -H "Content-Type: application/json" \
      -d '{"documentId": "ledger-2026-11", "source": "ledger.csv", "docType": "ledger", "lines": true}'
    ```

=== "Python (httpx)"

    ```python
    import os, httpx

    job = httpx.post(
        "http://127.0.0.1:3100/jobs",
        headers={"X-Internal-Token": os.environ["QAECHI_INTERNAL_TOKEN"]},
        json={"documentId": "ledger-2026-11", "source": "ledger.csv",
              "docType": "ledger", "lines": True},
    ).json()
    print(job["jobId"], job["status"])
    ```

=== "Response 202"

    ```json
    {
      "jobId": "fd5a740d-c1d1-4d90-969b-49be7f1496cf",
      "status": "queued",
      "documentId": "ledger-2026-11",
      "docType": "ledger",
      "createdAt": "2026-12-05T06:09:25.679046Z",
      "finishedAt": null,
      "error": null,
      "errorCode": null,
      "resultId": null,
      "attempts": 0
    }
    ```

=== "With fields"

    ```json
    {
      "documentId": "doc-1",
      "source": "2026-01/contract.pdf",
      "docType": "contract",
      "fields": [
        { "name": "party", "kind": "text", "description": "counterparty name" },
        { "name": "fee", "kind": "integer" }
      ],
      "lines": false,
      "period": "2026-01",
      "requestedBy": "user-42"
    }
    ```

### GET /jobs/{jobId} {#get-job}

```http
GET /jobs/{jobId}
```

Returns the job's status. Poll it until `status` is `succeeded` or `failed`; a job stops at
`QAECHI_JOB_TIMEOUT_SECONDS` (default 1800).

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `jobId` | path | string | yes | From `POST /jobs` |

**Returns** [`Job`](#job). On success `resultId` is set; on failure `error` and `errorCode` are.

**Errors** `401` bad token · `404` `{"detail": "job not found"}`: unknown ID, or the service
restarted with the default in-memory store.

=== "curl"

    ```bash
    curl -s http://127.0.0.1:3100/jobs/fd5a740d-c1d1-4d90-969b-49be7f1496cf \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN"
    ```

=== "Response 200"

    ```json
    {
      "jobId": "fd5a740d-c1d1-4d90-969b-49be7f1496cf",
      "status": "succeeded",
      "documentId": "ledger-2026-11",
      "docType": "ledger",
      "createdAt": "2026-12-05T06:09:25.679046Z",
      "finishedAt": "2026-12-05T06:09:25.685054Z",
      "error": null,
      "errorCode": null,
      "resultId": "d207c513-0a9c-4695-9a6e-63797379b605",
      "attempts": 0
    }
    ```

### GET /results {#get-results}

```http
GET /results?documentId={documentId}&limit={limit}&offset={offset}
```

Lists result summaries, newest first. Fetch the values of one with
[`GET /results/{resultId}`](#get-result).

| Name | In | Type | Default | Required | Description |
|---|---|---|---|---|---|
| `documentId` | query | string | | no | Only results for this document |
| `limit` | query | integer | `50` | no | Page size, 1 to 200 |
| `offset` | query | integer | `0` | no | Items to skip, 0 or more |

**Returns** [`ExtractionList`](#extractionlist).

**Errors** `401` bad token · `422` `limit` or `offset` out of range.

=== "curl"

    ```bash
    curl -s "http://127.0.0.1:3100/results?documentId=ledger-2026-11&limit=2" \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN"
    ```

=== "Response 200"

    ```json
    {
      "items": [
        {
          "id": "d207c513-0a9c-4695-9a6e-63797379b605",
          "jobId": "fd5a740d-c1d1-4d90-969b-49be7f1496cf",
          "documentId": "ledger-2026-11",
          "docType": "ledger",
          "route": "parser",
          "parser": "ledger",
          "groundedness": "yes",
          "stub": false,
          "createdAt": "2026-12-05T06:09:25.685054Z"
        }
      ],
      "total": 1,
      "limit": 2,
      "offset": 0
    }
    ```

### GET /results/{resultId} {#get-result}

```http
GET /results/{resultId}
```

Returns one full result: every value with its quote and page.

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| `resultId` | path | string | yes | `resultId` of a succeeded job, or `id` from `GET /results` |

**Returns** [`Extraction`](#extraction).

**Errors** `401` bad token · `404` `{"detail": "result not found"}`.

=== "curl"

    ```bash
    curl -s http://127.0.0.1:3100/results/d207c513-0a9c-4695-9a6e-63797379b605 \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN"
    ```

=== "Response 200"

    ```json
    {
      "id": "d207c513-0a9c-4695-9a6e-63797379b605",
      "jobId": "fd5a740d-c1d1-4d90-969b-49be7f1496cf",
      "documentId": "ledger-2026-11",
      "docType": "ledger",
      "route": "parser",
      "parser": "ledger",
      "parserVersion": "ledger-1",
      "fields": {},
      "lines": [
        {
          "label": "Design work",
          "amount": {
            "value": 1200000,
            "confidence": 1.0,
            "provenance": {
              "documentId": "ledger-2026-11",
              "chunkId": null,
              "page": 1,
              "quote": "Design work | 1 | 1,200,000"
            }
          }
        }
      ],
      "total": {
        "value": 1225000,
        "confidence": 1.0,
        "provenance": { "documentId": "ledger-2026-11", "chunkId": null, "page": 1, "quote": "Total |  | 1225000" }
      },
      "groundedness": "yes",
      "quoteCheck": { "checked": 0, "notInSource": [] },
      "stub": false,
      "notes": [],
      "payload": {},
      "createdAt": "2026-12-05T06:09:25.685054Z"
    }
    ```

### GET /parsers {#get-parsers}

```http
GET /parsers
```

Lists the registered [parser plugins](#parser-plugins). No parameters.

**Returns** a list of [`ParserInfo`](#parserinfo). **Errors** `401` bad token.

=== "curl"

    ```bash
    curl -s http://127.0.0.1:3100/parsers -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN"
    ```

=== "Response 200"

    ```json
    [
      { "name": "ledger", "version": "1", "docTypes": ["ledger"],
        "extensions": [".csv", ".xlsx", ".xlsm"], "sourceKinds": [] }
    ]
    ```

### GET /health {#get-health}

```http
GET /health
```

Reports what the service can do. Needs no token, so point load balancers and monitoring at it.
Its keys are snake_case, unlike the rest of the API.

| Key | Description |
|---|---|
| `status` | Always `ok` when the service answers |
| `version` | Installed version |
| `stub_mode` | `true` when no source is configured: every job returns `stub: true` |
| `source` | `s3`, `http`, `local` or `none` |
| `llm` | `true` when the model provider is set up: for `openai`, `OPENAI_API_KEY` and the `llm` extra |
| `llm_provider`, `llm_model` | `QAECHI_LLM_PROVIDER` and the model it uses ([Models](models.md)) |
| `store` | Job and result store: `memory`, `postgres`, `mysql` or `mongodb` |
| `queue` | `inline` or `kafka` |
| `cache` | Result cache backend, `off` when disabled ([Caching](caching-and-rate-limits.md)) |
| `llm_rate_limit` | `off`, `local` or `redis` |
| `pipeline_engine` | `langgraph` when installed, else `sequential` |
| `retrieve`, `rewrite` | `QAECHI_RETRIEVE` and `QAECHI_REWRITE` |
| `embedding_provider`, `embedding_dim` | `QAECHI_EMBEDDING_PROVIDER` and `QAECHI_EMBEDDING_DIM` |
| `parsers` | Names of the registered parsers |
| `optional_modules` | Which optional packages are importable |

=== "curl"

    ```bash
    curl -s http://127.0.0.1:3100/health
    ```

=== "Response 200"

    ```json
    {
      "status": "ok", "version": "2.6.1", "stub_mode": false, "source": "local",
      "llm": false, "llm_provider": "openai", "llm_model": "gpt-4o-mini",
      "store": "memory", "queue": "inline", "cache": "off",
      "llm_rate_limit": "off", "pipeline_engine": "sequential", "retrieve": false,
      "rewrite": false, "embedding_provider": "openai", "embedding_dim": 768,
      "parsers": ["ledger"],
      "optional_modules": { "httpx": true, "pdfplumber": true, "langgraph": false }
    }
    ```

---

## CLI

```text
qaechi-parser [--version] [-v] {serve,worker,parse,parsers} ...
```

| Global option | Description |
|---|---|
| `--version` | Print the version and exit |
| `-v`, `--verbose` | Log at INFO instead of WARNING |

The CLI exits with `2` on a usage error or a missing extra. An error while parsing prints a
traceback and exits with `1`. `python -m qaechi.parser` works the same way.

### parse {#cli-parse}

```text
qaechi-parser parse FILE --doc-type TYPE [--field SPEC]... [--lines] [--period P] [--source-kind K]
```

Runs [`parse()`](#parse) on one local file and prints the [`Extraction`](#extraction) as JSON.

| Option | Default | Required | Description |
|---|---|---|---|
| `FILE` | | yes | Local file to parse |
| `--doc-type` | | yes | Document type |
| `--field` | | no | `name[:kind[:description]]`, repeatable. `kind` defaults to `text` |
| `--lines` | off | no | Also extract line items and a total |
| `--period` | | no | Accounting period |
| `--source-kind` | | no | Picks between parsers of the same type |

```bash
qaechi-parser parse examples/ledger.csv --doc-type ledger
qaechi-parser parse contract.pdf --doc-type contract \
  --field "party:text:the counterparty name" --field "fee:integer:monthly fee"
```

### serve {#cli-serve}

```text
qaechi-parser serve [--host HOST] [--port PORT] [--reload]
```

Runs the [HTTP API](#http-api) with Uvicorn. Needs the `server` extra.

| Option | Default | Description |
|---|---|---|
| `--host` | `127.0.0.1` | Address to bind. Keep it on loopback or a private network |
| `--port` | `3100` | Port |
| `--reload` | off | Restart on code changes (development) |

### worker {#cli-worker}

```text
qaechi-parser worker [--processes N]
```

Runs Kafka consumers that execute queued jobs. Needs the `kafka` extra and
`QAECHI_KAFKA_BOOTSTRAP_SERVERS`. See [Queue mode](queue-mode.md).

| Option | Default | Description |
|---|---|---|
| `--processes` | `QAECHI_WORKER_PROCESSES` or `1` | Consumer processes |

### parsers {#cli-parsers}

```text
qaechi-parser parsers
```

Prints one registered parser per line: name, version, document types and extensions,
separated by tabs.

```text
ledger	1	ledger	.csv,.xlsx,.xlsm
```

### doctor {#cli-doctor}

```text
qaechi-parser doctor
```

Checks the setup and prints one line per part, with what to do under any line that is not
`ok`. Exit code 2 when a line is `fail`. No check sends a prompt or makes a billed call: the
`openai` provider lists the server's models, the `ollama` provider reads the model's details.

| Line | Checks |
|---|---|
| `LLM` | Provider, model, and that the server answers. Ollama: the model is downloaded, its context and whether it can reason. OpenAI-compatible: the key is accepted and the model is listed |
| `Retrieval` | Whether `QAECHI_RETRIEVE` can work with the provider |
| `Masking` | Whether ID numbers leave with the documents. `warn` when a model is external and `QAECHI_MASK_FOR_MODEL` is off |
| `Stored` | Which ID numbers are covered in stored quotes (`QAECHI_MASK_OUTPUT`) |
| `Source` | Where the service reads documents from |
| `Cache`, `Rate` | The result cache and the rate limit backends |

The service and the worker log the `LLM` line once when they start. A failure does not stop them.

---

## Types

Shared by Python and HTTP. The **Name** column is the JSON key; in Python use the snake_case
form (`documentId` → `document_id`). Python models live in `qaechi.parser.schemas`.

### Extraction

The result of one parse. A proposal: your code decides whether to accept it.

| Name | Type | Default | Description |
|---|---|---|---|
| `id` | string | | Result ID |
| `jobId` | string \| null | `null` | The job it came from. `null` for `parse()` and the CLI |
| `documentId` | string | | From the request |
| `docType` | string | | From the request |
| `route` | `parser` \| `llm` \| `stub` | | How it was read. `stub`: nothing was read |
| `parser` | string \| null | `null` | Parser name on the `parser` route |
| `parserVersion` | string \| null | `null` | `{parser}-{version}`, or `llm-{model}-p{prompt}` on the `llm` route |
| `fields` | map of [`FieldValue`](#fieldvalue) | `{}` | One entry per requested field, keyed by name |
| `lines` | [`LineItem`](#lineitem)[] | `[]` | Line items |
| `total` | [`FieldValue`](#fieldvalue) \| null | `null` | Total of the line items |
| `groundedness` | `yes` \| `no` \| `unknown` | `unknown` | See [Groundedness](#groundedness) |
| `quoteCheck` | [`QuoteCheck`](#quotecheck) | | Quotes not found in the source |
| `stub` | boolean | `false` | `true` when nothing was read. Never accept stub values |
| `notes` | string[] | `[]` | What was skipped or cut, such as pages with no text |
| `payload` | object | `{}` | Extra data from a parser; `retrieval` details when `QAECHI_RETRIEVE` is on; `structuredData` (JSON-LD) from HTML |
| `createdAt` | datetime | | ISO 8601, UTC |
| `sourceUrl` | string \| null | `null` | The request's `sourceUrl`, as is |
| `security` | [`SecurityReport`](#securityreport) \| null | `null` | What the security checks found. Always set on the `llm` route; on other routes only when numbers were covered |

### FieldValue

| Name | Type | Default | Description |
|---|---|---|---|
| `value` | string \| integer \| number \| null | `null` | The value. `null` means no evidence was found |
| `confidence` | number | `0.0` | 0 to 1. Parsers usually give `1.0` |
| `provenance` | [`Provenance`](#provenance) \| null | `null` | Where it was read |

### Provenance

| Name | Type | Default | Description |
|---|---|---|---|
| `documentId` | string | | The document |
| `chunkId` | integer \| null | `null` | Chunk the quote is in (`llm` route) |
| `page` | integer \| null | `null` | Page number, from 1 (HTML: heading section) |
| `quote` | string | | The text the value was read from, cut from the source as is |
| `locator` | string \| null | `null` | Where the section starts in an HTML document: `#anchor` or CSS path |
| `ocr` | boolean | `false` | The page was read by OCR (`QAECHI_OCR`). The quote is in the OCR text, which can differ from the paper: review the value |
| `masked` | boolean | `false` | ID numbers in the quote, or in the value of a sensitive field, were covered (`QAECHI_MASK_OUTPUT`, `sensitive`). The quote was checked before |

### SecurityReport

Page numbers and counts only, never text.

| Name | Type | Default | Description |
|---|---|---|---|
| `hiddenTextPages` | integer[] | `[]` | Pages with text no reader sees (`QAECHI_HIDDEN_TEXT`) |
| `instructionPages` | integer[] | `[]` | Pages with visible lines that address the model (`QAECHI_INSTRUCTION_CHECK`) |
| `maskedForModel` | map of integer | `{}` | Distinct ID numbers replaced before model calls, by kind (`QAECHI_MASK_FOR_MODEL`) |
| `maskedInOutput` | map of integer | `{}` | Distinct ID numbers covered in this result, by kind |

### LineItem

| Name | Type | Description |
|---|---|---|
| `label` | string | Line description |
| `amount` | [`FieldValue`](#fieldvalue) | Amount with its evidence |

### QuoteCheck

Filled on the `llm` route. The service holds the source text, so it checks that each quote the
model returned is really in it. Matching ignores width forms, typographic quotes and dashes,
table pipes, bold markers and runs of spaces; digits, signs and order must match exactly.

| Name | Type | Default | Description |
|---|---|---|---|
| `checked` | integer | `0` | Quotes checked |
| `notInSource` | string[] | `[]` | Fields whose quote was not found. Each one needs a human |

### Groundedness

| Value | When |
|---|---|
| `yes` | Read by a parser, or a model grader found the values supported. Never when a value has `provenance.ocr` (then `unknown`, with a note) |
| `no` | The model grader found a value not supported by the text |
| `unknown` | Stub, no model configured, nothing to grade, or grading failed |

The grader is also a model, so treat it as a signal. Base hard decisions on `stub`,
`quoteCheck` and your own checks.

### FieldSpec

| Name | Type | Default | Required | Description |
|---|---|---|---|---|
| `name` | string | | yes | Letters, digits and `_`, starting with a letter or `_`, up to 64 characters |
| `kind` | `text` \| `integer` \| `number` \| `date` | `text` | no | Value type. `integer` and `number` turn `1,200` into `1200` and `(5000)` into `-5000` |
| `description` | string | `""` | no | The question the value answers, such as `How long before the end must the tenant give notice?`. The model reads it together with `name`, so write it when the name alone is not clear. Up to 500 characters |
| `sensitive` | boolean | `false` | no | Cover ID numbers in the value and its quote before the result is stored, and the same numbers in other quotes, line labels and notes. Needs the `security` extra; without it the job fails with `invalid_request` |

### JobRequest

The body of [`POST /jobs`](#post-jobs); the parameter table there lists every field.

### Job

| Name | Type | Default | Description |
|---|---|---|---|
| `jobId` | string | | Job ID |
| `status` | `queued` \| `running` \| `succeeded` \| `failed` | | |
| `documentId` | string | | From the request |
| `docType` | string | | From the request |
| `createdAt` | datetime | | |
| `finishedAt` | datetime \| null | `null` | |
| `error` | string \| null | `null` | Message for people. Can change between releases |
| `errorCode` | string \| null | `null` | Failure class for programs: see [Error codes](#error-codes) |
| `resultId` | string \| null | `null` | Set when `succeeded` |
| `attempts` | integer | `0` | Deliveries in queue mode; `0` for in-process jobs |

### ExtractionList

| Name | Type | Description |
|---|---|---|
| `items` | `ExtractionSummary`[] | Newest first. Each has `id`, `jobId`, `documentId`, `docType`, `route`, `parser`, `groundedness`, `stub`, `createdAt` |
| `total` | integer | All matching results |
| `limit` | integer | Page size used |
| `offset` | integer | Offset used |

### ParserInfo

| Name | Type | Description |
|---|---|---|
| `name` | string | Parser name |
| `version` | string | Parser version |
| `docTypes` | string[] | Document types it reads |
| `extensions` | string[] | File extensions it reads |
| `sourceKinds` | string[] | `sourceKind` values it is limited to. Empty means any |

### Gate on the caller side {#gate}

A simple rule before you store values:

| Check | Action |
|---|---|
| `stub` is `true` | Reject |
| `quoteCheck.notInSource` is not empty | Send those fields to a person |
| A value you need has `provenance: null` | Send to a person; do not store it as zero |
| `groundedness` is `unknown` or `no` | Send to a person |
| A value has `provenance.ocr: true` | Send to a person: OCR misreads digits even with high confidence |

---

## Errors

### HTTP status codes

| Status | Body | When |
|---|---|---|
| `202` | [`Job`](#job) | `POST /jobs` accepted |
| `401` | `{"detail": "unauthorized"}` | `X-Internal-Token` missing or wrong |
| `404` | `{"detail": "job not found"}` or `"result not found"` | Unknown ID, or the in-memory store was reset by a restart |
| `422` | `{"detail": [...]}` | Body or query does not match the schema |
| `500` | `{"detail": "QAECHI_INTERNAL_TOKEN is not set. ..."}` | The service has no token configured |
| `503` | `{"detail": "queue unavailable, try again"}` | Queue mode and Kafka could not take the job |

A problem with the document itself is not an HTTP error: the job ends `failed` with an `errorCode`.

### Error codes

Set as `errorCode` on a failed [`Job`](#job) and in [result events](queue-mode.md#result-events).

| `errorCode` | Meaning | Retry helps? |
|---|---|---|
| `source_not_found` | The source does not exist | No |
| `source_too_large` | Over `QAECHI_SOURCE_MAX_MB` or the model input limits | No |
| `unsupported_format` | No reader or parser for the file, it is encrypted, or a parser rejected the layout | No |
| `invalid_request` | The request cannot run as given (path leaves the source folder, nothing to extract) | No |
| `timeout` | The job ran past `QAECHI_JOB_TIMEOUT_SECONDS` | Maybe |
| `rate_limited` | The model provider kept refusing calls | Later |
| `upstream_error` | A source store or model provider failed | Maybe |
| `max_attempts` | Delivered `QAECHI_WORKER_MAX_ATTEMPTS` times without finishing | No |
| `internal` | Anything else, or a code you do not know | Maybe |

---

## Configuration

Settings are environment variables. A `.env` file in the working directory is read when
`python-dotenv` is installed. Only `QAECHI_INTERNAL_TOKEN` is required, and only for the HTTP
routes; anything else that is missing turns its feature off, and `GET /health` shows what is on.
A value that does not parse falls back to the default.

### Service

| Variable | Default | Description |
|---|---|---|
| `QAECHI_INTERNAL_TOKEN` | *(required for HTTP)* | Shared token for `X-Internal-Token` |
| `QAECHI_API_DOCS` | off | `on` serves `/docs` and `/openapi.json`. Keep off in production |
| `QAECHI_PLUGINS` | | Comma-separated modules with [parser plugins](#parser-plugins) |
| `QAECHI_MEMORY_MAX_RESULTS` | `1000` | Results kept by the in-memory store |
| `QAECHI_LOG_FORMAT` | `text` | `json` for one JSON object per line ([Logs](observability.md#logs)) |
| `QAECHI_LOG_LEVEL` | `info` for the worker, `warning` otherwise | `debug`, `info`, `warning` or `error` |
| `QAECHI_HEALTH_PORT` | | Health port of `qaechi-parser worker` (`GET /health`); see [Queue mode](queue-mode.md#settings) |

### Sources

The first one set wins: S3, then URL, then folder. With none set, jobs run as stubs.

| Variable | Default | Description |
|---|---|---|
| `QAECHI_SOURCE_S3` | | `s3://bucket/prefix`. Needs the `s3` extra; credentials from the standard AWS chain |
| `QAECHI_S3_ENDPOINT_URL` | | For S3-compatible stores (MinIO, R2, Supabase Storage). Unset for AWS |
| `QAECHI_SOURCE_URL` | | Reads `{url}/{source}` over HTTP |
| `QAECHI_SOURCE_TOKEN` | | Bearer token for `QAECHI_SOURCE_URL` |
| `QAECHI_SOURCE_DIR` | | Reads files under this folder |
| `QAECHI_SOURCE_MAX_MB` | `100` | Larger sources fail with `source_too_large` |
| `QAECHI_PDF_PASSWORD` | | Password for encrypted PDFs |
| `QAECHI_PDF_ENGINE` | `auto` | `pdfplumber`, `pymupdf`, or `auto` (pymupdf when installed) |
| `QAECHI_HTML_MAIN` | `auto` | `auto` leaves page navigation and chrome out of HTML (better with the `html` extra), `off` reads the whole page |
| `QAECHI_OCR` | `off` | `tesseract` reads PDF pages without a text layer and `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff` files. Needs the `ocr` extra and the Tesseract program |
| `QAECHI_OCR_LANG` | `kor+eng` | Tesseract languages joined by `+`; each needs its language data installed |
| `QAECHI_OCR_DPI` | `300` | Resolution a PDF page is rendered at before OCR, 150 to 600 |
| `QAECHI_OCR_MAX_PAGES` | `50` | Pages read by OCR per document; the rest stay empty and a note lists them |
| `QAECHI_OCR_PAGE_TIMEOUT_SECONDS` | `60` | Time limit per page; a page over it stays empty with a note |

### Model

| Variable | Default | Description |
|---|---|---|
| `OPENAI_API_KEY` | | Turns on the `llm` route and grading (with the `llm` extra) |
| `QAECHI_LLM_MODEL` | `gpt-4o-mini` | Chat model. See [Choosing an LLM](models.md) |
| `QAECHI_EMBEDDING_MODEL` | `text-embedding-3-small` | Embedding model for retrieval |
| `QAECHI_EMBEDDING_DIM` | `768` | Embedding size. Changing it means re-indexing |
| `QAECHI_LLM_TIMEOUT_SECONDS` | `120` | Per model call |
| `QAECHI_LLM_MAX_RETRIES` | `2` | Retries per model call |

### Limits and pipeline

Inputs over a limit fail instead of being cut. Retrieval and rewrite change results, so measure
before turning them on.

| Variable | Default | Description |
|---|---|---|
| `QAECHI_JOB_TIMEOUT_SECONDS` | `1800` | A job stops with `timeout` after this |
| `QAECHI_LLM_MAX_INPUT_CHARS` | `200000` | Text sent to the model in one call |
| `QAECHI_EMBED_MAX_CHUNKS` | `3000` | Chunks embedded for one document |
| `QAECHI_RETRIEVE` | off | `on` sends only the relevant chunks of long documents |
| `QAECHI_RETRIEVE_MIN_CHARS` | `12000` | Documents shorter than this are sent whole |
| `QAECHI_SEARCH_MIN_SCORE` | `0.30` | Lowest similarity kept by retrieval, 0 to 1 |
| `QAECHI_REWRITE` | off | `on` extracts once more with the full text when grading says `no` |

### Security

| Variable | Default | Description |
|---|---|---|
| `QAECHI_HIDDEN_TEXT` | `drop` | Text no reader sees: `drop` leaves it out of what the model reads, `report` keeps it, both write a note; `keep` does not look |
| `QAECHI_INSTRUCTION_CHECK` | `on` | `off` stops looking for visible lines that address the model |
| `QAECHI_MASK_FOR_MODEL` | `off` | `external` replaces ID numbers before text goes to a model outside your network, `always` before every model call (`security` extra) |
| `QAECHI_MASK_KINDS` | `rrn,frn,brn,crn,card,account,passport,license,secret` | What `QAECHI_MASK_FOR_MODEL` replaces; `phone` and `email` can be added |
| `QAECHI_MASK_OUTPUT` | | Kinds covered in stored quotes, such as `rrn,brn`, or `default` for the list above (`security` extra). A wrong kind stops `serve`, `worker` and `parse` at start |

### Storage, queue, cache and telemetry

These have their own pages with full tables.

| Variables | Page |
|---|---|
| `QAECHI_DATABASE_URL`, `QAECHI_DATABASE_POOL_SIZE`, `QAECHI_QUEUE`, `QAECHI_KAFKA_*`, `QAECHI_WORKER_*` | [Queue mode](queue-mode.md#settings) |
| `QAECHI_REDIS_URL`, `QAECHI_CACHE*`, `QAECHI_LLM_RPM`, `QAECHI_LLM_TPM`, `QAECHI_LLM_MAX_WAIT_SECONDS`, `QAECHI_LLM_RATE_LIMIT_RETRIES` | [Caching and rate limits](caching-and-rate-limits.md#settings) |
| `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`, `QAECHI_OTEL` | [Observability](observability.md) |

Every variable with a comment: [`.env.example`](https://github.com/qaechi/qaechi-parser/blob/main/.env.example).
