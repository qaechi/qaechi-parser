---
title: 내 앱에서 사용하기
description: Python, Node.js, TypeScript, Java 애플리케이션에서 qaechi-parser를 의존성으로 선언하고 호출하는 방법과 qaechi-examples의 실행 가능한 샘플.
---

# 내 앱에서 사용하기

qaechi-parser는 Python 엔진입니다. **Python 앱은 바로 import하고, 다른 언어의 앱은 qaechi-parser를
서비스로 띄워 HTTP API를 호출합니다.** 두 방식 모두 같은 JSON을 돌려줍니다. 모든 값에 `quote`와
`page`가 붙습니다.

언어별로 실행하고 테스트까지 마친 샘플은
**[qaechi/qaechi-examples](https://github.com/qaechi/qaechi-examples/blob/main/README.ko.md)**에 있습니다.


## 의존성 선언

=== "Python"

    ```toml
    # pyproject.toml
    [project]
    dependencies = [
      "qaechi-parser[parse] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7",
    ]
    ```

    또는 `pip install "qaechi-parser[parse] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7"`.
    extras: `parse`(PDF, PPTX, XLSX), `llm`(LLM 경로), `all`.

=== "Node.js / TypeScript"

    내 앱은 **서비스**에 의존합니다. 앱 옆에 띄우세요.

    ```yaml
    # docker-compose.yml
    services:
      qaechi-parser:
        build: https://github.com/qaechi/qaechi-parser.git#qaechi-parser-v1.2.7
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

`source`는 서비스의 `QAECHI_SOURCE_DIR` 기준 경로이거나 객체 저장소(`QAECHI_SOURCE_URL`)의 키입니다.
`/health`를 제외한 모든 호출에 `X-Internal-Token` 헤더를 보냅니다. 전체 필드는
[HTTP API](../api.md)를 참고하세요.

## 운영 전에 확인할 것

- **서비스를 외부에 열지 마세요.** loopback이나 사설망에만 바인딩하세요. 토큰을 가진 사람은 소스 폴더의 문서를 읽을 수 있습니다.
- **`null`은 "검토 필요"로 처리하세요.** 근거가 없는 값은 추측하지 않고 `null`로 돌아옵니다.
- **`quoteCheck.notInSource`를 확인하세요.** 모델이 준 인용 중 원문에 없는 것이 여기에 나옵니다.
- **타임아웃을 두세요.** LLM 경로에서 큰 문서는 몇 분 걸릴 수 있습니다. 요청 하나를 붙잡지 말고 상태를 조회하세요.
- **모델을 의도적으로 고르세요.** [LLM 모델 선택 가이드](models.md)를 참고하세요. 샘플은 내장 파서를 쓰므로 키가 필요 없습니다.

[English](../use-from-your-app.md)
