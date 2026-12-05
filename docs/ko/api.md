---
title: API 레퍼런스
description: "qaechi-parser API 레퍼런스: Python parse() 호출, HTTP 경로, CLI, 인용문과 페이지가 담긴 결과 타입, 오류 코드, 환경 변수."
---

# API 레퍼런스

qaechi-parser는 세 가지 방법으로 호출합니다. 셋 다 같은 엔진, 같은 타입, 같은 설정을 쓰므로 CLI로 읽은
결과와 HTTP로 읽은 결과의 모양이 같습니다.

| 방법 | 진입점 | 설치 | 이럴 때 씁니다 |
|---|---|---|---|
| [Python](#python-api) | `qaechi.parser.parse()` | `pip install "qaechi-parser[parse]"` | 앱이 Python이고 파일이 로컬 디스크에 있을 때 |
| [HTTP](#http-api) | `qaechi-parser serve` 기동 후 `POST /jobs` | `pip install "qaechi-parser[server,parse]"` | 앱이 다른 언어이거나 파일이 공유 저장소에 있을 때 |
| [CLI](#cli) | `qaechi-parser parse FILE` | `pip install "qaechi-parser[parse]"` | 파일을 직접 시험해 볼 때, 스크립트, CI |

정해진 양식이 없는 문서를 모델로 읽으려면 `llm` extra와 `OPENAI_API_KEY`를 추가합니다.
extra 전체 목록은 [README](https://github.com/qaechi/qaechi-parser#install-options)에 있습니다.

## 공통 규칙 {#conventions}

| 항목 | 규칙 |
|---|---|
| 이름 | JSON 키는 camelCase(`documentId`), Python 속성은 snake_case(`document_id`)입니다. Python 모델은 입력으로 두 표기를 모두 받습니다 |
| 결과는 제안입니다 | 확정된 값은 없습니다. 값을 받아들일지는 호출하는 쪽 코드가 정합니다. [호출 측 검증](#gate)을 참고하세요 |
| `null` 값 | `null`은 근거를 찾지 못했다는 뜻입니다. 추측값도 0도 아닙니다 |
| 인증(HTTP) | `GET /health`를 뺀 모든 경로에 `X-Internal-Token` 헤더가 필요합니다 |
| 기본 URL(HTTP) | 기본값은 `http://127.0.0.1:3100`입니다(`qaechi-parser serve --host --port`) |
| 호환성 | 필드 이름과 경로는 시맨틱 버저닝을 따릅니다. `errorCode` 값은 마이너 버전에서 늘어날 수 있으니 모르는 값은 `internal`로 다룹니다 |

---

## Python API {#python-api}

패키지는 `parse`와 아래 타입을 내보냅니다. `qp`로 가져옵니다.

```python
import qaechi.parser as qp
```

| 이름 | 종류 | 설명 |
|---|---|---|
| [`parse`](#parse) | 함수 | 로컬 파일 하나를 현재 프로세스에서 파싱합니다 |
| [`Extraction`](#extraction) | 모델 | 결과 |
| [`FieldValue`](#fieldvalue) | 모델 | 신뢰도와 근거가 붙은 값 하나 |
| [`Provenance`](#provenance) | 모델 | 값을 읽어 온 인용문과 페이지 |
| [`LineItem`](#lineitem) | 모델 | 표의 한 줄(항목명과 금액) |
| [`FieldSpec`](#fieldspec) | 모델 | 추출을 요청하는 필드 |
| [`JobRequest`](#jobrequest) | 모델 | `POST /jobs`의 본문 |
| `__version__` | str | 설치된 버전. 예: `"2.6.1"` |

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

로컬 파일을 현재 프로세스에서 파싱하고 결과를 돌려줍니다. 서버, 작업 저장소, 토큰을 쓰지 않으며 아무것도
저장하지 않습니다. 실패하면 실패한 작업으로 남지 않고 예외가 발생합니다.

**매개변수**

| 이름 | 타입 | 기본값 | 필수 | 설명 |
|---|---|---|---|---|
| `path` | `str` | | 예 | 로컬 파일 경로. 그대로 읽으며 `QAECHI_SOURCE_*` 설정은 쓰지 않습니다 |
| `doc_type` | `str` | | 예 | 문서 유형, 1~64자. 이 유형과 확장자에 등록된 [파서 플러그인](#parser-plugins)이 있으면 파서가 읽고, 없으면 모델이 읽습니다 |
| `fields` | `list[FieldSpec | dict] | None` | `None` | 아니요 | 추출할 필드, 최대 50개. dict는 [`FieldSpec`](#fieldspec)으로 읽습니다. 모델 경로에서 쓰며, 파서는 무시할 수 있습니다 |
| `lines` | `bool` | `False` | 아니요 | 품목 줄과 합계도 추출합니다(모델 경로) |
| `period` | `str | None` | `None` | 아니요 | 회계 기간. 예: `"2026-01"`, 최대 32자. 파서에 전달됩니다 |
| `source_kind` | `str | None` | `None` | 아니요 | 같은 `doc_type`의 파서가 여럿일 때 고릅니다. 예: 두 거래처의 청구서. 최대 64자 |
| `document_id` | `str | None` | 새 UUID | 아니요 | 문서에 붙일 내 ID, 최대 200자. 모든 `provenance.documentId`에 들어갑니다 |

**반환값** [`Extraction`](#extraction). `jobId`는 `null`입니다.

파일을 읽을 수단이 없으면(맞는 파서도 없고 모델도 설정되지 않음) `parse()`는 예외를 내지 않습니다.
`stub: true`, 모든 값이 `null`, 이유가 `notes`에 담긴 결과를 돌려줍니다.

**예외**

| 예외 | 발생 조건 | `errorCode` |
|---|---|---|
| `FileNotFoundError` | `path`가 파일이 아님 | |
| `pydantic.ValidationError` | 인자가 위 제한을 넘거나 필드 이름이나 `kind`가 잘못됨 | |
| `qaechi.parser.errors.InvalidRequest` | 모델 경로인데 `fields`가 없고 `lines=False`라서 추출할 것이 없음 | `invalid_request` |
| `qaechi.parser.errors.UnsupportedFormat` | 확장자를 읽을 리더가 없거나, `QAECHI_PDF_PASSWORD` 없이 암호화된 PDF | `unsupported_format` |
| `qaechi.parser.registry.LayoutError` | 파서가 예상하지 못한 레이아웃을 만남 | `unsupported_format` |
| `qaechi.parser.llm.InputTooLarge` | 텍스트가 `QAECHI_LLM_MAX_INPUT_CHARS`를, 청크가 `QAECHI_EMBED_MAX_CHUNKS`를 넘음 | `source_too_large` |
| `qaechi.parser.pipeline.graph.JobTimeout` | 실행 시간이 `QAECHI_JOB_TIMEOUT_SECONDS`를 넘음 | `timeout` |
| `ImportError` | 형식에 필요한 extra가 설치되지 않음. 예: `[parse]` 없이 PDF | |
| 모델 제공자 오류 | 모델 API가 실패하거나 호출을 계속 거절함 | `upstream_error`, `rate_limited` |

[`error_code(exc)`](#error-code-function)는 HTTP 서비스가 보고할 것과 같은 코드를 돌려줍니다.

**예시**

=== "코드"

    ```python
    import qaechi.parser as qp

    # 함께 들어 있는 예제 원장 파일. 기본 ledger 파서가 읽으므로 모델이 필요 없습니다.
    result = qp.parse("examples/ledger.csv", "ledger", document_id="ledger-2026-11")

    for line in result.lines:
        print(line.label, line.amount.value, line.amount.provenance.quote)
    print("total", result.total.value)
    ```

=== "출력"

    ```text
    Design work 1200000 Design work | 1 | 1,200,000
    Hosting 30000 Hosting | 12 | 30000
    Refund -5000 Refund | 1 | (5000)
    total 1225000
    ```

=== "모델 사용"

    ```python
    import qaechi.parser as qp

    # 필요: pip install "qaechi-parser[all]"과 OPENAI_API_KEY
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

예외를 [오류 코드](#error-codes) 중 하나로 분류합니다. 예외 연쇄(`__cause__`, `__context__`)를 따라가며,
맞는 것이 없으면 `internal`을 돌려줍니다.

| 이름 | 타입 | 기본값 | 필수 | 설명 |
|---|---|---|---|---|
| `exc` | `BaseException` | | 예 | 분류할 예외 |

**반환값** `str`, `qaechi.parser.errors.ERROR_CODES` 중 하나. **예외** 없음.

```python
from qaechi.parser.errors import UnsupportedFormat, error_code

print(error_code(UnsupportedFormat("encrypted PDF")))   # unsupported_format
print(error_code(FileNotFoundError("a.pdf")))           # internal

# parse()를 감싸 재시도할지 정합니다.
# try:
#     result = qp.parse(path, doc_type, fields=fields)
# except Exception as exc:
#     code = error_code(exc)
```

### 파서 플러그인 {#parser-plugins}

파서는 정해진 레이아웃 하나를 직접 읽으며 모델을 호출하지 않습니다. 파서가 읽은 값은
`route: "parser"`, `groundedness: "yes"`가 됩니다.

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

| 이름 | 타입 | 기본값 | 필수 | 설명 |
|---|---|---|---|---|
| `name` | `str` | | 예 | 파서 고유 이름. 같은 이름으로 다시 등록하면 교체됩니다 |
| `doc_types` | `set[str]` | | 예 | 읽을 문서 유형 |
| `extensions` | `tuple[str, ...]` | | 예 | 읽을 확장자. 예: `(".xlsx",)`. 대소문자를 구분하지 않습니다 |
| `version` | `str` | `"1"` | 아니요 | `parserVersion: "{name}-{version}"`과 `GET /parsers`에 표시됩니다 |
| `source_kinds` | `set[str]` | 비어 있음 | 아니요 | 이 `sourceKind` 값에만 맞춥니다. 비어 있으면 모두 맞습니다 |

데코레이터를 붙인 함수는 `ParseInput`을 받아 `ParseOutput`을 돌려줍니다(둘 다
`qaechi.parser.registry`). 파일이 예상과 다르면 `LayoutError`를 발생시킵니다.

| `ParseInput` | 타입 | | `ParseOutput` | 타입 |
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
    header_found = True  # 여기서 doc.path를 읽습니다
    if not header_found:
        raise LayoutError("not an ACME invoice")   # 잘못 읽느니 멈춥니다
    return ParseOutput(fields={"invoice_no": FieldValue(
        value="A-001", confidence=1.0,
        provenance=Provenance(document_id=doc.document_id, page=1, quote="Invoice No. A-001"))})
```

플러그인은 기본 내장 파서, `QAECHI_PLUGINS`에 적은 모듈, `qaechi.parsers` entry point 그룹에서 불러옵니다.
여러 개가 맞으면 마지막에 등록된 것이 이깁니다.

```toml
[project.entry-points."qaechi.parsers"]
acme = "my_package.acme"
```

실행해 볼 수 있는 플러그인: [`examples/key_value_parser.py`](https://github.com/qaechi/qaechi-parser/blob/main/examples/key_value_parser.py).

---

## HTTP API {#http-api}

`qaechi-parser serve`로 서비스를 기동합니다. 파싱에는 수 초에서 수 분이 걸리므로 서비스는 작업 단위로
동작합니다. 작업을 제출하고, 상태를 polling한 다음, 결과를 읽습니다.

```mermaid
sequenceDiagram
  participant App as 내 앱
  participant Q as qaechi-parser
  App->>Q: POST /jobs
  Q-->>App: 202 Job {status: queued}
  loop succeeded 또는 failed가 될 때까지
    App->>Q: GET /jobs/{jobId}
  end
  App->>Q: GET /results/{resultId}
  Q-->>App: Extraction
```

| 메서드 | 경로 | 토큰 | 반환값 |
|---|---|---|---|
| <span class="qaechi-verb qaechi-verb--post">POST</span> | [`/jobs`](#post-jobs) | 필요 | `202` [`Job`](#job) |
| <span class="qaechi-verb">GET</span> | [`/jobs/{jobId}`](#get-job) | 필요 | [`Job`](#job) |
| <span class="qaechi-verb">GET</span> | [`/results`](#get-results) | 필요 | [`ExtractionList`](#extractionlist) |
| <span class="qaechi-verb">GET</span> | [`/results/{resultId}`](#get-result) | 필요 | [`Extraction`](#extraction) |
| <span class="qaechi-verb">GET</span> | [`/parsers`](#get-parsers) | 필요 | [`ParserInfo`](#parserinfo) 목록 |
| <span class="qaechi-verb">GET</span> | [`/health`](#get-health) | 불필요 | 서비스 상태 |
| <span class="qaechi-verb">GET</span> | `/docs`, `/openapi.json` | 불필요 | Swagger UI와 스키마. `QAECHI_API_DOCS=on`일 때만 |

### 인증 {#authentication}

서비스의 `QAECHI_INTERNAL_TOKEN`을 `X-Internal-Token` 헤더로 보냅니다. 토큰은 두 번째 방어선입니다.
브라우저가 닿지 못하도록 서비스는 `127.0.0.1`이나 사설 네트워크에 바인드합니다.

| 헤더 | 필수 | 설명 |
|---|---|---|
| `X-Internal-Token` | `/health`를 빼고 필수 | 공유 비밀값. 상수 시간으로 비교합니다 |
| `Content-Type: application/json` | `POST /jobs`에서 | |

오류는 `{"detail": "..."}` 형태로 돌아옵니다. `422`는 `detail`에 문제 목록이 담깁니다.
전체 상태 코드: [HTTP 상태 코드](#http-status-codes).

### POST /jobs {#post-jobs}

```http
POST /jobs
```

파싱 작업을 만들고 곧바로 `202`를 돌려줍니다. 기본으로는 같은 프로세스에서 작업을 실행하고,
`QAECHI_QUEUE=kafka`이면 worker가 처리하도록 Kafka 토픽에 넣습니다([큐 모드](queue-mode.md)).

**요청 본문** [`JobRequest`](#jobrequest)

| 이름 | 타입 | 기본값 | 필수 | 설명 |
|---|---|---|---|---|
| `documentId` | string | | 예 | 문서에 붙일 내 ID, 1~200자 |
| `source` | string | | 예 | 파일 위치, 1~1000자. `QAECHI_SOURCE_DIR` 아래 경로이거나 `QAECHI_SOURCE_URL`, `QAECHI_SOURCE_S3` 아래 키입니다. 파일 내용이 아니라 이름을 보냅니다 |
| `docType` | string | | 예 | 문서 유형, 1~64자 |
| `fields` | [`FieldSpec`](#fieldspec)[] | `[]` | 아니요 | 추출할 필드, 최대 50개 |
| `lines` | boolean | `false` | 아니요 | 품목 줄과 합계도 추출합니다 |
| `period` | string | `null` | 아니요 | 회계 기간, 최대 32자 |
| `sourceKind` | string | `null` | 아니요 | 같은 `docType`의 파서가 여럿일 때 고릅니다, 최대 64자 |
| `requestedBy` | string | `null` | 아니요 | 요청한 사람. 감사 로그용이며 최대 200자 |

**반환값** `queued` 상태의 [`Job`](#job)과 함께 `202`.

**오류** `401` 토큰 오류 · `422` 본문 오류 · `500` 토큰 미설정 ·
`503` 큐 모드에서 Kafka를 쓸 수 없음(작업은 `failed`로 저장됩니다).
없는 `source`나 소스 폴더 밖을 가리키는 경로(`..`)는 여기서 받아들인 뒤, 작업이
`source_not_found`나 `invalid_request`로 실패합니다.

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

=== "응답 202"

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

=== "필드 지정"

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

작업 상태를 돌려줍니다. `status`가 `succeeded`나 `failed`가 될 때까지 polling합니다. 작업은
`QAECHI_JOB_TIMEOUT_SECONDS`(기본 1800)에서 멈춥니다.

| 이름 | 위치 | 타입 | 필수 | 설명 |
|---|---|---|---|---|
| `jobId` | path | string | 예 | `POST /jobs`에서 받은 값 |

**반환값** [`Job`](#job). 성공하면 `resultId`가, 실패하면 `error`와 `errorCode`가 채워집니다.

**오류** `401` 토큰 오류 · `404` `{"detail": "job not found"}`: 모르는 ID이거나, 기본 인메모리 저장소를
쓰는 서비스가 재시작됨.

=== "curl"

    ```bash
    curl -s http://127.0.0.1:3100/jobs/fd5a740d-c1d1-4d90-969b-49be7f1496cf \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN"
    ```

=== "응답 200"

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

결과 요약 목록을 최신순으로 돌려줍니다. 값 전체는
[`GET /results/{resultId}`](#get-result)로 가져옵니다.

| 이름 | 위치 | 타입 | 기본값 | 필수 | 설명 |
|---|---|---|---|---|---|
| `documentId` | query | string | | 아니요 | 이 문서의 결과만 |
| `limit` | query | integer | `50` | 아니요 | 페이지 크기, 1~200 |
| `offset` | query | integer | `0` | 아니요 | 건너뛸 개수, 0 이상 |

**반환값** [`ExtractionList`](#extractionlist).

**오류** `401` 토큰 오류 · `422` `limit`이나 `offset`이 범위를 벗어남.

=== "curl"

    ```bash
    curl -s "http://127.0.0.1:3100/results?documentId=ledger-2026-11&limit=2" \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN"
    ```

=== "응답 200"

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

결과 하나를 통째로 돌려줍니다. 모든 값에 인용문과 페이지가 붙어 있습니다.

| 이름 | 위치 | 타입 | 필수 | 설명 |
|---|---|---|---|---|
| `resultId` | path | string | 예 | 성공한 작업의 `resultId`, 또는 `GET /results`의 `id` |

**반환값** [`Extraction`](#extraction).

**오류** `401` 토큰 오류 · `404` `{"detail": "result not found"}`.

=== "curl"

    ```bash
    curl -s http://127.0.0.1:3100/results/d207c513-0a9c-4695-9a6e-63797379b605 \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN"
    ```

=== "응답 200"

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

등록된 [파서 플러그인](#parser-plugins) 목록을 돌려줍니다. 매개변수는 없습니다.

**반환값** [`ParserInfo`](#parserinfo) 목록. **오류** `401` 토큰 오류.

=== "curl"

    ```bash
    curl -s http://127.0.0.1:3100/parsers -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN"
    ```

=== "응답 200"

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

서비스가 무엇을 할 수 있는지 알려 줍니다. 토큰이 필요 없으므로 로드 밸런서와 모니터링이 이 경로를 보게 합니다.
다른 API와 달리 키가 snake_case입니다.

| 키 | 설명 |
|---|---|
| `status` | 서비스가 응답하면 항상 `ok` |
| `version` | 설치된 버전 |
| `stub_mode` | 소스가 설정되지 않으면 `true`. 이때 모든 작업이 `stub: true`를 돌려줍니다 |
| `source` | `s3`, `http`, `local`, `none` 중 하나 |
| `llm` | `OPENAI_API_KEY`가 설정되고 `llm` extra가 설치되면 `true` |
| `store` | 작업과 결과 저장소: `memory`, `postgres`, `mysql`, `mongodb` |
| `queue` | `inline` 또는 `kafka` |
| `cache` | 결과 캐시 백엔드. 꺼져 있으면 `off`([캐시](caching-and-rate-limits.md)) |
| `llm_rate_limit` | `off`, `local`, `redis` 중 하나 |
| `pipeline_engine` | 설치되어 있으면 `langgraph`, 아니면 `sequential` |
| `retrieve`, `rewrite` | `QAECHI_RETRIEVE`와 `QAECHI_REWRITE` |
| `embedding_dim` | `QAECHI_EMBEDDING_DIM` |
| `parsers` | 등록된 파서 이름 |
| `optional_modules` | 어떤 선택 패키지를 import할 수 있는지 |

=== "curl"

    ```bash
    curl -s http://127.0.0.1:3100/health
    ```

=== "응답 200"

    ```json
    {
      "status": "ok", "version": "2.6.1", "stub_mode": false, "source": "local",
      "llm": false, "store": "memory", "queue": "inline", "cache": "off",
      "llm_rate_limit": "off", "pipeline_engine": "sequential", "retrieve": false,
      "rewrite": false, "embedding_dim": 768, "parsers": ["ledger"],
      "optional_modules": { "httpx": true, "pdfplumber": true, "langgraph": false }
    }
    ```

---

## CLI {#cli}

```text
qaechi-parser [--version] [-v] {serve,worker,parse,parsers} ...
```

| 전역 옵션 | 설명 |
|---|---|
| `--version` | 버전을 출력하고 끝냅니다 |
| `-v`, `--verbose` | WARNING 대신 INFO 수준으로 로그를 남깁니다 |

사용법이 틀렸거나 extra가 없으면 종료 코드 `2`로 끝납니다. 파싱 중 오류가 나면 traceback을 출력하고
`1`로 끝납니다. `python -m qaechi.parser`도 똑같이 동작합니다.

### parse {#cli-parse}

```text
qaechi-parser parse FILE --doc-type TYPE [--field SPEC]... [--lines] [--period P] [--source-kind K]
```

로컬 파일 하나에 [`parse()`](#parse)를 실행하고 [`Extraction`](#extraction)을 JSON으로 출력합니다.

| 옵션 | 기본값 | 필수 | 설명 |
|---|---|---|---|
| `FILE` | | 예 | 파싱할 로컬 파일 |
| `--doc-type` | | 예 | 문서 유형 |
| `--field` | | 아니요 | `name[:kind[:description]]`, 여러 번 쓸 수 있습니다. `kind` 기본값은 `text` |
| `--lines` | 꺼짐 | 아니요 | 품목 줄과 합계도 추출합니다 |
| `--period` | | 아니요 | 회계 기간 |
| `--source-kind` | | 아니요 | 같은 유형의 파서가 여럿일 때 고릅니다 |

```bash
qaechi-parser parse examples/ledger.csv --doc-type ledger
qaechi-parser parse contract.pdf --doc-type contract \
  --field "party:text:the counterparty name" --field "fee:integer:monthly fee"
```

### serve {#cli-serve}

```text
qaechi-parser serve [--host HOST] [--port PORT] [--reload]
```

[HTTP API](#http-api)를 Uvicorn으로 기동합니다. `server` extra가 필요합니다.

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--host` | `127.0.0.1` | 바인드할 주소. loopback이나 사설 네트워크로 둡니다 |
| `--port` | `3100` | 포트 |
| `--reload` | 꺼짐 | 코드가 바뀌면 다시 시작합니다(개발용) |

### worker {#cli-worker}

```text
qaechi-parser worker [--processes N]
```

큐에 들어온 작업을 실행하는 Kafka consumer를 기동합니다. `kafka` extra와
`QAECHI_KAFKA_BOOTSTRAP_SERVERS`가 필요합니다. [큐 모드](queue-mode.md)를 참고하세요.

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--processes` | `QAECHI_WORKER_PROCESSES` 또는 `1` | consumer 프로세스 수 |

### parsers {#cli-parsers}

```text
qaechi-parser parsers
```

등록된 파서를 한 줄에 하나씩 출력합니다. 이름, 버전, 문서 유형, 확장자가 탭으로 구분됩니다.

```text
ledger	1	ledger	.csv,.xlsx,.xlsm
```

---

## 타입 {#types}

Python과 HTTP가 함께 씁니다. **이름** 열은 JSON 키이며, Python에서는 snake_case로 씁니다
(`documentId` → `document_id`). Python 모델은 `qaechi.parser.schemas`에 있습니다.

### Extraction {#extraction}

파싱 한 번의 결과입니다. 제안일 뿐이며, 받아들일지는 내 코드가 정합니다.

| 이름 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `id` | string | | 결과 ID |
| `jobId` | string \| null | `null` | 결과를 만든 작업. `parse()`와 CLI에서는 `null` |
| `documentId` | string | | 요청에서 온 값 |
| `docType` | string | | 요청에서 온 값 |
| `route` | `parser` \| `llm` \| `stub` | | 읽은 방법. `stub`은 아무것도 읽지 못했다는 뜻 |
| `parser` | string \| null | `null` | `parser` 경로일 때 파서 이름 |
| `parserVersion` | string \| null | `null` | `{parser}-{version}`, `llm` 경로에서는 `llm-{model}-p{prompt}` |
| `fields` | [`FieldValue`](#fieldvalue) 맵 | `{}` | 요청한 필드마다 하나, 이름이 키 |
| `lines` | [`LineItem`](#lineitem)[] | `[]` | 품목 줄 |
| `total` | [`FieldValue`](#fieldvalue) \| null | `null` | 품목 줄의 합계 |
| `groundedness` | `yes` \| `no` \| `unknown` | `unknown` | [근거 판정](#groundedness) 참고 |
| `quoteCheck` | [`QuoteCheck`](#quotecheck) | | 원문에서 찾지 못한 인용문 |
| `stub` | boolean | `false` | 아무것도 읽지 못하면 `true`. stub 값은 절대 받아들이지 않습니다 |
| `notes` | string[] | `[]` | 건너뛰거나 잘린 내용. 예: 텍스트가 없는 페이지 |
| `payload` | object | `{}` | 파서가 더한 데이터. `QAECHI_RETRIEVE`가 켜져 있으면 `retrieval` 정보 |
| `createdAt` | datetime | | ISO 8601, UTC |

### FieldValue {#fieldvalue}

| 이름 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `value` | string \| integer \| number \| null | `null` | 값. `null`은 근거를 찾지 못했다는 뜻 |
| `confidence` | number | `0.0` | 0~1. 파서는 보통 `1.0` |
| `provenance` | [`Provenance`](#provenance) \| null | `null` | 값을 읽은 위치 |

### Provenance {#provenance}

| 이름 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `documentId` | string | | 문서 |
| `chunkId` | integer \| null | `null` | 인용문이 있는 청크(`llm` 경로) |
| `page` | integer \| null | `null` | 페이지 번호, 1부터 |
| `quote` | string | | 값을 읽은 원문. 원문에서 그대로 잘라 온 텍스트 |

### LineItem {#lineitem}

| 이름 | 타입 | 설명 |
|---|---|---|
| `label` | string | 항목명 |
| `amount` | [`FieldValue`](#fieldvalue) | 근거가 붙은 금액 |

### QuoteCheck {#quotecheck}

`llm` 경로에서 채워집니다. 원문은 서비스만 가지고 있으므로, 모델이 돌려준 인용문이 정말 원문에 있는지
서비스가 확인합니다. 전각·반각 차이, 따옴표와 대시 모양, 표 구분선, 굵게 표시, 연속 공백은 무시하고
비교하며, 숫자와 부호와 순서는 정확히 같아야 합니다.

| 이름 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `checked` | integer | `0` | 확인한 인용문 수 |
| `notInSource` | string[] | `[]` | 인용문을 찾지 못한 필드. 모두 사람이 확인해야 합니다 |

### 근거 판정 {#groundedness}

| 값 | 조건 |
|---|---|
| `yes` | 파서가 읽었거나, 모델 판정기가 값이 원문에 뒷받침된다고 봄 |
| `no` | 모델 판정기가 원문에 뒷받침되지 않는 값을 찾음 |
| `unknown` | stub, 모델 미설정, 판정할 값 없음, 판정 실패 |

판정기도 모델이므로 참고 신호로만 씁니다. 중요한 결정은 `stub`, `quoteCheck`, 그리고 직접 하는
확인을 기준으로 합니다.

### FieldSpec {#fieldspec}

| 이름 | 타입 | 기본값 | 필수 | 설명 |
|---|---|---|---|---|
| `name` | string | | 예 | 영문자, 숫자, `_`. 영문자나 `_`로 시작하며 최대 64자 |
| `kind` | `text` \| `integer` \| `number` \| `date` | `text` | 아니요 | 값 타입. `integer`와 `number`는 `1,200`을 `1200`으로, `(5000)`을 `-5000`으로 바꿉니다 |
| `description` | string | `""` | 아니요 | 모델에 주는 설명, 최대 500자 |

### JobRequest {#jobrequest}

[`POST /jobs`](#post-jobs)의 본문입니다. 모든 필드는 그 절의 매개변수 표에 있습니다.

### Job {#job}

| 이름 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `jobId` | string | | 작업 ID |
| `status` | `queued` \| `running` \| `succeeded` \| `failed` | | |
| `documentId` | string | | 요청에서 온 값 |
| `docType` | string | | 요청에서 온 값 |
| `createdAt` | datetime | | |
| `finishedAt` | datetime \| null | `null` | |
| `error` | string \| null | `null` | 사람이 읽는 메시지. 버전마다 바뀔 수 있습니다 |
| `errorCode` | string \| null | `null` | 프로그램이 읽는 실패 분류. [오류 코드](#error-codes) 참고 |
| `resultId` | string \| null | `null` | `succeeded`일 때 채워짐 |
| `attempts` | integer | `0` | 큐 모드에서 전달된 횟수. 같은 프로세스에서 실행한 작업은 `0` |

### ExtractionList {#extractionlist}

| 이름 | 타입 | 설명 |
|---|---|---|
| `items` | `ExtractionSummary`[] | 최신순. 각각 `id`, `jobId`, `documentId`, `docType`, `route`, `parser`, `groundedness`, `stub`, `createdAt`을 가집니다 |
| `total` | integer | 조건에 맞는 결과 전체 수 |
| `limit` | integer | 사용한 페이지 크기 |
| `offset` | integer | 사용한 offset |

### ParserInfo {#parserinfo}

| 이름 | 타입 | 설명 |
|---|---|---|
| `name` | string | 파서 이름 |
| `version` | string | 파서 버전 |
| `docTypes` | string[] | 읽는 문서 유형 |
| `extensions` | string[] | 읽는 확장자 |
| `sourceKinds` | string[] | 제한된 `sourceKind` 값. 비어 있으면 모두 |

### 호출 측 검증 {#gate}

값을 저장하기 전에 적용할 간단한 규칙입니다.

| 확인 | 조치 |
|---|---|
| `stub`이 `true` | 거부합니다 |
| `quoteCheck.notInSource`가 비어 있지 않음 | 해당 필드를 사람에게 넘깁니다 |
| 필요한 값의 `provenance`가 `null` | 사람에게 넘깁니다. 0으로 저장하지 않습니다 |
| `groundedness`가 `unknown`이나 `no` | 사람에게 넘깁니다 |

---

## 오류 {#errors}

### HTTP 상태 코드 {#http-status-codes}

| 상태 | 본문 | 조건 |
|---|---|---|
| `202` | [`Job`](#job) | `POST /jobs` 접수 |
| `401` | `{"detail": "unauthorized"}` | `X-Internal-Token`이 없거나 틀림 |
| `404` | `{"detail": "job not found"}` 또는 `"result not found"` | 모르는 ID이거나, 재시작으로 인메모리 저장소가 비워짐 |
| `422` | `{"detail": [...]}` | 본문이나 쿼리가 스키마와 맞지 않음 |
| `500` | `{"detail": "QAECHI_INTERNAL_TOKEN is not set. ..."}` | 서비스에 토큰이 설정되지 않음 |
| `503` | `{"detail": "queue unavailable, try again"}` | 큐 모드에서 Kafka가 작업을 받지 못함 |

문서 자체의 문제는 HTTP 오류가 아닙니다. 작업이 `errorCode`와 함께 `failed`로 끝납니다.

### 오류 코드 {#error-codes}

실패한 [`Job`](#job)의 `errorCode`와 [결과 이벤트](queue-mode.md#result-events)에 들어갑니다.

| `errorCode` | 뜻 | 재시도하면? |
|---|---|---|
| `source_not_found` | 소스가 없음 | 소용없음 |
| `source_too_large` | `QAECHI_SOURCE_MAX_MB`나 모델 입력 한도를 넘음 | 소용없음 |
| `unsupported_format` | 읽을 수 있는 리더나 파서가 없거나, 암호화되었거나, 파서가 레이아웃을 거부함 | 소용없음 |
| `invalid_request` | 요청을 그대로 실행할 수 없음(경로가 소스 폴더 밖, 추출할 항목 없음) | 소용없음 |
| `timeout` | `QAECHI_JOB_TIMEOUT_SECONDS`를 넘김 | 될 수 있음 |
| `rate_limited` | 모델 제공자가 호출을 계속 거절함 | 나중에 |
| `upstream_error` | 소스 저장소나 모델 제공자 오류 | 될 수 있음 |
| `max_attempts` | `QAECHI_WORKER_MAX_ATTEMPTS`번 전달되고도 끝나지 않음 | 소용없음 |
| `internal` | 그 밖의 오류, 또는 모르는 코드 | 될 수 있음 |

---

## 설정 {#configuration}

설정은 환경 변수로 합니다. `python-dotenv`가 설치되어 있으면 작업 디렉터리의 `.env` 파일을 읽습니다.
필수는 `QAECHI_INTERNAL_TOKEN` 하나이며 HTTP 경로에만 필요합니다. 나머지는 빠지면 해당 기능이 꺼지고,
무엇이 켜져 있는지는 `GET /health`에서 확인합니다. 해석할 수 없는 값은 기본값으로 돌아갑니다.

### 서비스 {#service}

| 변수 | 기본값 | 설명 |
|---|---|---|
| `QAECHI_INTERNAL_TOKEN` | *(HTTP에 필수)* | `X-Internal-Token`용 공유 토큰 |
| `QAECHI_API_DOCS` | 꺼짐 | `on`이면 `/docs`와 `/openapi.json`을 제공합니다. 운영에서는 끕니다 |
| `QAECHI_PLUGINS` | | [파서 플러그인](#parser-plugins)이 든 모듈, 쉼표로 구분 |
| `QAECHI_MEMORY_MAX_RESULTS` | `1000` | 인메모리 저장소가 보관하는 결과 수 |

### 소스 {#sources}

먼저 설정된 것이 쓰입니다. 순서는 S3, URL, 폴더입니다. 아무것도 없으면 작업이 stub으로 실행됩니다.

| 변수 | 기본값 | 설명 |
|---|---|---|
| `QAECHI_SOURCE_S3` | | `s3://bucket/prefix`. `s3` extra가 필요하며 자격 증명은 표준 AWS 체인에서 가져옵니다 |
| `QAECHI_S3_ENDPOINT_URL` | | S3 호환 저장소(MinIO, R2, Supabase Storage)용. AWS면 비워 둡니다 |
| `QAECHI_SOURCE_URL` | | HTTP로 `{url}/{source}`를 읽습니다 |
| `QAECHI_SOURCE_TOKEN` | | `QAECHI_SOURCE_URL`용 Bearer 토큰 |
| `QAECHI_SOURCE_DIR` | | 이 폴더 아래 파일을 읽습니다 |
| `QAECHI_SOURCE_MAX_MB` | `100` | 더 큰 소스는 `source_too_large`로 실패합니다 |
| `QAECHI_PDF_PASSWORD` | | 암호화된 PDF의 비밀번호 |
| `QAECHI_PDF_ENGINE` | `auto` | `pdfplumber`, `pymupdf`, `auto`(pymupdf가 설치되어 있으면 pymupdf) |

### 모델 {#model}

| 변수 | 기본값 | 설명 |
|---|---|---|
| `OPENAI_API_KEY` | | `llm` 경로와 근거 판정을 켭니다(`llm` extra와 함께) |
| `QAECHI_LLM_MODEL` | `gpt-4o-mini` | 채팅 모델. [LLM 모델 선택](models.md) 참고 |
| `QAECHI_EMBEDDING_MODEL` | `text-embedding-3-small` | 검색용 임베딩 모델 |
| `QAECHI_EMBEDDING_DIM` | `768` | 임베딩 크기. 바꾸면 다시 색인해야 합니다 |
| `QAECHI_LLM_TIMEOUT_SECONDS` | `120` | 모델 호출 한 번의 제한 시간 |
| `QAECHI_LLM_MAX_RETRIES` | `2` | 모델 호출 한 번의 재시도 횟수 |

### 한도와 파이프라인 {#limits-and-pipeline}

한도를 넘는 입력은 잘리지 않고 실패합니다. 검색(retrieve)과 재추출(rewrite)은 결과를 바꾸므로 켜기 전에
측정합니다.

| 변수 | 기본값 | 설명 |
|---|---|---|
| `QAECHI_JOB_TIMEOUT_SECONDS` | `1800` | 이 시간이 지나면 작업이 `timeout`으로 멈춥니다 |
| `QAECHI_LLM_MAX_INPUT_CHARS` | `200000` | 한 번의 호출로 모델에 보내는 텍스트 길이 |
| `QAECHI_EMBED_MAX_CHUNKS` | `3000` | 문서 하나에서 임베딩하는 청크 수 |
| `QAECHI_RETRIEVE` | 꺼짐 | `on`이면 긴 문서에서 관련 청크만 보냅니다 |
| `QAECHI_RETRIEVE_MIN_CHARS` | `12000` | 이보다 짧은 문서는 통째로 보냅니다 |
| `QAECHI_SEARCH_MIN_SCORE` | `0.30` | 검색이 남기는 최소 유사도, 0~1 |
| `QAECHI_REWRITE` | 꺼짐 | `on`이면 판정이 `no`일 때 전체 텍스트로 한 번 더 추출합니다 |

### 저장소, 큐, 캐시, 텔레메트리 {#storage-queue-cache-and-telemetry}

전체 표는 각 페이지에 있습니다.

| 변수 | 페이지 |
|---|---|
| `QAECHI_DATABASE_URL`, `QAECHI_DATABASE_POOL_SIZE`, `QAECHI_QUEUE`, `QAECHI_KAFKA_*`, `QAECHI_WORKER_*` | [큐 모드](queue-mode.md#settings) |
| `QAECHI_REDIS_URL`, `QAECHI_CACHE*`, `QAECHI_LLM_RPM`, `QAECHI_LLM_TPM`, `QAECHI_LLM_MAX_WAIT_SECONDS`, `QAECHI_LLM_RATE_LIMIT_RETRIES` | [캐시와 호출 한도](caching-and-rate-limits.md#settings) |
| `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`, `QAECHI_OTEL` | [관측성](observability.md) |

모든 변수와 주석: [`.env.example`](https://github.com/qaechi/qaechi-parser/blob/main/.env.example).

[English](../api.md)
