---
title: 내 앱에서 사용하기
description: Python, Node.js, TypeScript, Java 애플리케이션에서 qaechi-parser를 의존성으로 선언하고 호출하는 방법, 근거 JSON 읽는 법, 오류 대응, 운영 준비.
---

# 내 앱에서 사용하기

qaechi-parser는 Python 엔진입니다. **Python 앱은 바로 import하고, 다른 언어의 앱은 qaechi-parser를
서비스로 띄워 HTTP API를 호출합니다.** 두 방식 모두 같은 JSON을 돌려주며, 모든 값에 `quote`와
`page`가 붙습니다.

언어별 실행 가능한 샘플은
**[qaechi/qaechi-examples](https://github.com/qaechi/qaechi-examples/blob/main/README.ko.md)**에 있고,
변경이 있을 때마다 CI가 실제 qaechi-parser를 상대로 모든 샘플을 실행합니다.

## 방식 고르기

<div class="grid cards" markdown>

-   :material-language-python:{ .lg .middle } **라이브러리, 내 프로세스 안에서**

    ---

    `import qaechi.parser` 후 `parse()`를 호출합니다. 서버도, 토큰도, 네트워크 왕복도 없습니다.

    **이럴 때:** 앱이 Python인 경우. 스크립트, 노트북, FastAPI, Django 백엔드, 배치 작업.

    [:octicons-arrow-right-24: Python 샘플](https://github.com/qaechi/qaechi-examples/tree/main/parser/python-library)

-   :material-server-network:{ .lg .middle } **서비스, HTTP로**

    ---

    qaechi-parser를 앱 옆에 띄우고 `POST /jobs`를 호출합니다. 작업은 백그라운드에서 실행됩니다.

    **이럴 때:** 앱이 Node.js, TypeScript, Java 등인 경우, 문서가 큰 경우, 여러 앱이 파서 하나를
    함께 쓰는 경우.

    [:octicons-arrow-right-24: HTTP 샘플](https://github.com/qaechi/qaechi-examples/blob/main/README.ko.md)

</div>

## 의존성 선언

=== "Python"

    ```toml
    # pyproject.toml
    [project]
    dependencies = [
      "qaechi-parser[parse]>=2.3,<3",
    ]
    ```

    또는 `pip install "qaechi-parser[parse]"`.
    extras: `parse`(PDF, PPTX, XLSX), `llm`(모델 기반 추출), `all`.

=== "Node.js / TypeScript"

    내 앱은 **서비스**에 의존합니다. 앱 옆에 띄우세요.

    ```yaml
    # docker-compose.yml
    services:
      qaechi-parser:
        build: https://github.com/qaechi/qaechi-parser.git#qaechi-parser-v2.3.0
        environment:
          QAECHI_INTERNAL_TOKEN: ${QAECHI_INTERNAL_TOKEN}
          QAECHI_SOURCE_DIR: /data
        volumes: ["./documents:/data:ro"]
        ports: ["127.0.0.1:3100:3100"]
    ```

    npm 패키지는 필요 없습니다. Node 20 이상에는 `fetch`가 있습니다.
    [Node.js](https://github.com/qaechi/qaechi-examples/tree/main/parser/node-express) 또는
    [TypeScript](https://github.com/qaechi/qaechi-examples/tree/main/parser/typescript-node)
    샘플의 작은 클라이언트를 복사해 쓰세요.

=== "Java"

    같은 compose 설정으로 **서비스**를 띄우고, Spring Web MVC를 추가합니다
    (`RestClient`와 Jackson이 함께 들어옵니다).

    ```xml
    <dependency>
      <groupId>org.springframework.boot</groupId>
      <artifactId>spring-boot-starter-webmvc</artifactId>
    </dependency>
    ```

    [Spring Boot 샘플](https://github.com/qaechi/qaechi-examples/tree/main/parser/java-spring-boot)의
    `qaechi` 패키지를 복사해 쓰세요.

항상 릴리스 태그로 고정하세요. `main`은 릴리스 사이에 바뀔 수 있습니다.

## 호출하기

=== "Python"

    ```python
    import qaechi.parser as qp

    result = qp.parse("ledger.csv", "ledger", lines=True)
    for line in result.lines:
        print(line.label, line.amount.value, line.amount.provenance.quote)
    ```

=== "JavaScript"

    ```js
    import { createQaechiClient } from "./qaechiClient.js";

    const qaechi = createQaechiClient({ baseUrl: process.env.QAECHI_PARSER_URL, token: process.env.QAECHI_INTERNAL_TOKEN });
    const result = await qaechi.extract({ source: "ledger.csv", docType: "ledger", lines: true });
    ```

=== "TypeScript"

    ```ts
    import { QaechiParserClient } from "./client.js";

    const result = await new QaechiParserClient().extract({ source: "ledger.csv", docType: "ledger", lines: true });
    result.total?.value;   // 1225000
    ```

=== "Java"

    ```java
    Extraction result = parserClient.extract("ledger.csv", "ledger", true, List.of());
    result.total().provenance().quote();   // "Total |  | 1225000"
    ```

=== "curl"

    ```bash
    curl -s -X POST http://127.0.0.1:3100/jobs \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN" -H "Content-Type: application/json" \
      -d '{"documentId":"ledger-2026-11","source":"ledger.csv","docType":"ledger","lines":true}'
    # -> {"jobId":"...","status":"queued",...}   이후 GET /jobs/{jobId}로 상태 조회
    ```

서비스 방식에서 `extract` 한 번은 요청 세 번으로 이루어집니다.

```mermaid
sequenceDiagram
  participant App as 내 앱
  participant Q as qaechi-parser 서비스
  App->>Q: POST /jobs {documentId, source, docType, fields, lines}
  Q-->>App: 202 {jobId, status: queued}
  loop succeeded 또는 failed가 될 때까지
    App->>Q: GET /jobs/{jobId}
  end
  App->>Q: GET /results/{resultId}
  Q-->>App: Extraction (값마다 quote와 page)
```

`source`는 서비스의 `QAECHI_SOURCE_DIR` 기준 경로이거나 객체 저장소(`QAECHI_SOURCE_URL` 또는
`QAECHI_SOURCE_S3`)의 키입니다.
파일은 서비스가 직접 읽으므로 내용이 아니라 이름만 보냅니다. `/health`를 제외한 모든 호출에
`X-Internal-Token` 헤더를 보냅니다. 전체 필드는 [HTTP API](../api.md)를 참고하세요.

### S3에 있는 소스

파일이 AWS S3나 S3 호환 저장소(MinIO, Cloudflare R2, Supabase Storage)에 있다면 `s3` extra를
설치하고 버킷과 접두어(선택)를 지정합니다.

```bash
pip install "qaechi-parser[server,parse,s3]"
QAECHI_SOURCE_S3=s3://my-bucket/inbox            # source "2026/a.pdf" → 키 inbox/2026/a.pdf
QAECHI_S3_ENDPOINT_URL=http://minio:9000         # AWS S3가 아닌 저장소에만
```

자격 증명은 AWS 표준 순서를 따릅니다. `AWS_ACCESS_KEY_ID`와 `AWS_SECRET_ACCESS_KEY`, 프로필,
또는 머신이나 파드의 IAM 역할입니다. 서비스는 읽기(`s3:GetObject`)만 합니다. 키가 없으면 작업이
`source not found`로 실패하고, `QAECHI_SOURCE_MAX_MB`(기본 100)는 다른 소스와 똑같이 적용됩니다.
`QAECHI_SOURCE_S3`를 설정하면 `QAECHI_SOURCE_URL`과 `QAECHI_SOURCE_DIR` 대신 이것을 씁니다.

## 결과 읽기

모든 값에 근거가 붙습니다. 번호를 누르면 각 필드의 의미가 나옵니다.

```json
{
  "route": "parser", // (1)!
  "groundedness": "yes", // (2)!
  "lines": [
    {
      "label": "Design work",
      "amount": {
        "value": 1200000, // (3)!
        "confidence": 1.0,
        "provenance": { "page": 1, "quote": "Design work | 1 | 1,200,000" } // (4)!
      }
    }
  ],
  "total": {
    "value": 1225000,
    "provenance": { "page": 1, "quote": "Total |  | 1225000" }
  },
  "fields": {
    "fee": { "value": null, "provenance": null } // (5)!
  },
  "quoteCheck": { "checked": 4, "notInSource": [] }, // (6)!
  "notes": [] // (7)!
}
```

1.  읽은 방식: `parser`, `llm`, `stub`(소스나 모델이 설정되지 않아 모든 값이 `null`).
2.  결과에 대한 2차 점검: `yes`, `no`, `unknown`. 보장이 아니라 신호로 다루세요.
3.  숫자는 숫자로 돌아옵니다. `(5000)`은 `-5000`, `1,200,000`은 `1200000`이 됩니다.
4.  값을 읽어 온 원문 그대로의 텍스트와 쪽 번호입니다. 화면에서 값 옆에 함께 보여 주세요.
5.  `null`은 **근거를 찾지 못했다**는 뜻이며 추측값이 아닙니다. 0으로 저장하지 말고 검토로 보내세요.
6.  모델이 준 인용 중 문서에 없는 것입니다. 여기 있는 항목은 사람이 확인해야 합니다.
7.  읽지 못한 부분입니다. 예: 텍스트가 없는 쪽(OCR 없는 스캔본).

## 문제가 생기면

| 증상 | 원인 | 조치 |
|---|---|---|
| `401` | `X-Internal-Token`이 없거나 틀림 | 서비스를 띄울 때 쓴 토큰과 같은 값을 보내세요 |
| `500`과 "QAECHI_INTERNAL_TOKEN is not set" | 서비스에 토큰이 설정되지 않음 | 서비스에 `QAECHI_INTERNAL_TOKEN`을 설정하세요 |
| `422` | 요청 본문이 스키마와 맞지 않음 | 필드 이름(camelCase)과 `source`, `docType`이 있는지 확인하세요 |
| `/jobs/{id}`, `/results/{id}`가 `404` | 없는 ID이거나 서비스가 재시작됨 | 결과는 기본적으로 메모리에만 저장됩니다. 아래 *운영 전에* 참고 |
| 작업 `status: failed` | 파일이 없거나, 읽을 수 없거나, 양식이 파서와 맞지 않음 | 작업의 `error`를 읽고 파일이나 `docType`을 고치세요 |
| 모든 값이 `null`, `route: stub` | 소스 폴더나 모델이 설정되지 않음 | `QAECHI_SOURCE_DIR`, 자유 형식 문서라면 모델도 설정하세요 |
| Java에서 본문 없는 `400` 또는 `422` | JDK HTTP 클라이언트가 HTTP/2 전환을 요청함 | 샘플처럼 `HttpClient.Version.HTTP_1_1`로 클라이언트를 만드세요 |
| 상태 조회가 끝나지 않음 | 큰 문서 | 마감 시간을 두고 계속 조회하세요. 작업은 `QAECHI_JOB_TIMEOUT_SECONDS`에 멈춥니다 |

## 운영 전에

<div class="grid cards" markdown>

-   :material-shield-lock:{ .lg .middle } **보안**

    ---

    서비스는 loopback이나 사설망에만 바인딩하세요. 토큰을 가진 사람은 소스 폴더의 문서를 읽을 수
    있습니다. 토큰은 비밀 저장소에 두고 주기적으로 바꾸며, `/docs`는 꺼 두세요.

-   :material-database:{ .lg .middle } **상태 저장**

    ---

    작업과 결과는 기본적으로 **메모리**에만 있어 재시작하면 사라집니다. 작업이 성공하면 결과를
    바로 내 데이터베이스로 옮기거나, 영구 저장 `Store`를 연결하세요.

-   :material-heart-pulse:{ .lg .middle } **상태 확인**

    ---

    `GET /health`는 토큰 없이 버전, 소스, 모델, 파서 목록을 알려 줍니다. 로드밸런서와 모니터링을
    여기에 연결하세요.

-   :material-pin:{ .lg .middle } **버전과 모델**

    ---

    릴리스 태그와 모델 ID(`QAECHI_LLM_MODEL`)를 고정하고, 바꾸기 전에 내 샘플로 다시 확인하세요.
    [LLM 모델 선택 가이드](models.md)를 참고하세요.

</div>

[English](../use-from-your-app.md)
