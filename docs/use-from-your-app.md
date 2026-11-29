---
title: Use from your app
description: How to declare qaechi-parser as a dependency and call it from Python, Node.js, TypeScript and Java applications, with runnable samples in qaechi-examples.
---

# Use from your app

qaechi-parser is a Python engine. **Python apps import it. Apps in other languages run it as a
service and call its HTTP API.** Both return the same JSON: every value with its `quote` and
`page`.

Runnable, tested samples for each language live in
**[qaechi/qaechi-examples](https://github.com/qaechi/qaechi-examples)**.


## Declare the dependency

=== "Python"

    ```toml
    # pyproject.toml
    [project]
    dependencies = [
      "qaechi-parser[parse] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7",
    ]
    ```

    Or `pip install "qaechi-parser[parse] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7"`.
    Extras: `parse` (PDF, PPTX, XLSX), `llm` (LLM route), `all`.

=== "Node.js / TypeScript"

    Your app depends on the **service**. Run it next to your app:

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

    No npm package is needed: Node 20+ has `fetch`. Copy the small client from the
    [Node.js](https://github.com/qaechi/qaechi-examples/tree/main/parser/node-express) or
    [TypeScript](https://github.com/qaechi/qaechi-examples/tree/main/parser/typescript-node) sample.

=== "Java"

    Run the **service** with the same compose snippet, then add Spring Web MVC
    (it brings `RestClient` and Jackson):

    ```xml
    <dependency>
      <groupId>org.springframework.boot</groupId>
      <artifactId>spring-boot-starter-webmvc</artifactId>
    </dependency>
    ```

    Copy the `qaechi` package from the
    [Spring Boot sample](https://github.com/qaechi/qaechi-examples/tree/main/parser/java-spring-boot).

Always pin a release tag. `main` can change between releases.

## Call it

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

Through the service, one `extract` call does three requests:

```mermaid
sequenceDiagram
  participant App as Your app
  participant Q as qaechi-parser service
  App->>Q: POST /jobs {documentId, source, docType, fields, lines}
  Q-->>App: 202 {jobId, status: queued}
  loop until succeeded or failed
    App->>Q: GET /jobs/{jobId}
  end
  App->>Q: GET /results/{resultId}
  Q-->>App: Extraction (values with quote and page)
```

`source` is a path relative to the service's `QAECHI_SOURCE_DIR`, or a key in its object store
(`QAECHI_SOURCE_URL`). Every call except `/health` sends the `X-Internal-Token` header. See the
[HTTP API](api.md) for every field.

## Before production

- **Keep the service private.** Bind it to loopback or a private network; anyone with the token can read documents in its source folder.
- **Treat `null` as "needs review".** A value without evidence is `null`, never a guess.
- **Check `quoteCheck.notInSource`.** It lists quotes the model gave that are not in the file.
- **Set timeouts.** Large documents can take minutes on the LLM route; poll, do not hold one request open.
- **Pick a model on purpose.** See [Choosing an LLM](models.md); the samples need no key because they use a built-in parser.

[한국어](ko/use-from-your-app.md)
