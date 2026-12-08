---
description: qaechi-parser를 설치하고 CLI, Python, HTTP API로 첫 문서를 파싱합니다. 모든 값에 원문 인용과 페이지가 붙는 처리 흐름도 함께 설명합니다.
---

# 시작하기

## 설치

=== "파서만"

    ```bash
    pip install "qaechi-parser[parse]"
    ```

=== "모델과 함께"

    ```bash
    pip install "qaechi-parser[all]"
    export OPENAI_API_KEY=...
    ```

    무료 모델과 로컬 모델도 됩니다(Ollama, Gemini 무료 등급). [LLM 모델 선택](models.md)을
    참고하세요.

PDF는 pdfplumber(MIT)로 읽습니다. PyMuPDF는 AGPL-3.0 라이선스의 선택 엔진입니다.
`pip install "qaechi-parser[pymupdf]"`로 추가하고, `QAECHI_PDF_ENGINE`으로 엔진을 고릅니다.

## 파일 파싱하기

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
    pip install "qaechi-parser[parse,server]"
    qaechi-parser serve   # 127.0.0.1:3100
    curl -X POST http://127.0.0.1:3100/jobs \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN" -H "Content-Type: application/json" \
      -d '{"documentId":"doc-1","source":"ledger.csv","docType":"ledger"}'
    ```

!!! tip "아직 API 키가 없다면"
    API 키가 없으면 qaechi-parser는 **stub 모드**로 돌고 값을 모두 `null`로 돌려줍니다.
    모델을 설정하기 전에 화면부터 연결해 볼 수 있습니다.

## 처리 흐름

요청 하나가 **작업(job)** 하나가 됩니다. 파이프라인이 문서를 읽을 방법을 고르고, 모든 작업은 같은
`save` 단계에서 끝나므로 결과의 형태는 항상 같습니다.

### 흐름

```mermaid
flowchart LR
  CLI(["CLI<br/>qaechi-parser parse"]) --> F
  API(["HTTP<br/>POST /jobs"]) --> Q["작업 접수<br/>202 + jobId"] --> F
  F["<b>fetch</b><br/>로컬 파일 또는<br/>HTTP 오브젝트 저장소"] --> R["<b>read</b><br/>docType과 형식에<br/>맞는 읽기 방식"]
  R --> V["<b>save</b><br/>값마다 인용과<br/>페이지가 붙은 Extraction"]
  V --> ST[("저장<br/>작업 성공")]
  classDef key stroke:#e0b400,stroke-width:2.5px
  classDef io stroke-dasharray:2 2
  class R,V key
  class CLI,API,Q io
```

### 추출 단계 자세히

```mermaid
flowchart TB
  L["<b>load</b><br/>PDF, PPTX, XLSX, CSV, TXT, MD<br/>모든 시트, 도형, 차트, 노트"]
  C["<b>chunk</b><br/>크기 한도 안에서<br/>표는 머리글과 함께"]
  R["<b>index + retrieve</b><br/>선택 QAECHI_RETRIEVE: 항목마다 상위 6개 청크<br/>끄면 모든 청크"]
  E["<b>extract</b><br/>구조화 출력, 값마다 인용"]
  G["<b>grade</b><br/>yes / no / unknown"]
  GD{"판정 no, QAECHI_REWRITE 켜짐,<br/>더할 문맥이 남음?"}
  W["<b>rewrite</b><br/>모든 청크로 넓힘"]
  QC["<b>quote check</b><br/>모든 인용을 원문 그대로 대조<br/>못 찾으면 quoteCheck.notInSource"]
  V["<b>save</b>"]
  L --> C --> R --> E --> G --> GD
  GD -- "예, 한 번" --> W
  W --> E
  GD -- "그 밖" --> QC --> V
  classDef key stroke:#e0b400,stroke-width:2.5px
  classDef decide stroke:#e0b400,stroke-dasharray:4 3
  classDef io stroke-dasharray:2 2
  class E,QC,V key
  class GD decide
```

| 단계 | 하는 일 | 멈출 수 있는 곳 |
|---|---|---|
| **fetch** | 로컬 경로를 읽거나 HTTP 오브젝트 저장소에서 내려받은 뒤, 파서 레지스트리에서 `docType`과 확장자(와 `sourceKind`)에 맞는 읽기 방식을 찾습니다. | 소스 백엔드가 없거나 문서를 읽을 방법이 없으면 **stub 모드**입니다. |
| **parse** | 등록된 플러그인이 파일을 직접 읽습니다. 신뢰도는 1.0입니다. | 파일이 예상한 양식과 다르면 `LayoutError`로 멈춥니다. 잘못 읽느니 실패합니다. |
| **load** | 파일을 위치 정보가 붙은 페이지로 바꿉니다. 숨김 시트를 포함한 모든 시트, 그룹 도형, 차트 값, 발표자 노트까지 읽습니다. | 텍스트가 없는 페이지는 `notes`에 적힙니다. |
| **chunk** | 페이지를 크기 한도 안에서 자릅니다. 표는 항상 머리글과 함께 남습니다. | |
| **index / retrieve** | *선택(`QAECHI_RETRIEVE`).* 긴 문서를 항목마다 상위 6개 청크로 좁힙니다. 끄면 모든 청크를 보냅니다. | |
| **extract** | 요청한 항목으로 구조화 출력을 받습니다. 값마다 `quote`가 붙습니다. | 확실하지 않은 값은 `null`로 돌아옵니다. |
| **grade** | 두 번째 단계가 결과를 `yes` / `no` / `unknown`으로 판정합니다. 키가 없으면 `unknown`입니다. | |
| **rewrite** | *선택(`QAECHI_REWRITE`).* 판정이 분명한 `no`이면 전체 문맥으로 한 번 더 추출합니다. | 최대 한 번이고, 더할 문맥이 남아 있을 때만 합니다. |
| **save** | `Extraction`을 만들고, 모든 인용을 원문과 그대로 대조한 뒤 저장하고 작업을 `succeeded`로 표시합니다. | 단계마다 작업 기한(`QAECHI_JOB_TIMEOUT_SECONDS`, 기본 1,800초)을 확인합니다. 끝난 결과는 항상 저장합니다. |

형식별 읽기 규칙은 [파싱 기준](parsing-rules.md)에, 함수와 HTTP 경로, 환경 변수는
[API 레퍼런스 (영문)](../api.md)에 있습니다.
