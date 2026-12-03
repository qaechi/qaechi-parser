---
title: Use from your app
description: How to declare qaechi-parser as a dependency and call it from Python, Node.js, TypeScript and Java applications, read its evidence JSON, handle errors and run it in production.
---

# Use from your app

qaechi-parser is a Python engine. **Python apps import it. Apps in other languages run it as a
service and call its HTTP API.** Both return the same JSON: every value with its `quote` and
`page`.

Runnable samples for every language live in
**[qaechi/qaechi-examples](https://github.com/qaechi/qaechi-examples)**, and CI runs each of them
against a real qaechi-parser on every change.

## Pick a way

<div class="grid cards" markdown>

-   :material-language-python:{ .lg .middle } **Library, in your process**

    ---

    `import qaechi.parser` and call `parse()`. No server, no token, no network hop.

    **Use when** your app is Python: scripts, notebooks, FastAPI or Django back ends, batch jobs.

    [:octicons-arrow-right-24: Python samples](https://github.com/qaechi/qaechi-examples/tree/main/parser/python-library)

-   :material-server-network:{ .lg .middle } **Service, over HTTP**

    ---

    Run qaechi-parser next to your app and call `POST /jobs`. Jobs run in the background.

    **Use when** your app is Node.js, TypeScript, Java or anything else, when documents are large,
    or when several apps share one parser.

    [:octicons-arrow-right-24: HTTP samples](https://github.com/qaechi/qaechi-examples#pick-a-sample)

</div>

## Declare the dependency

=== "Python"

    ```toml
    # pyproject.toml
    [project]
    dependencies = [
      "qaechi-parser[parse]>=2.3,<3",
    ]
    ```

    Or `pip install "qaechi-parser[parse]"`.
    Extras: `parse` (PDF, PPTX, XLSX), `llm` (model-based extraction), `all`.

=== "Node.js / TypeScript"

    Your app depends on the **service**. Run it next to your app:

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

=== "curl"

    ```bash
    curl -s -X POST http://127.0.0.1:3100/jobs \
      -H "X-Internal-Token: $QAECHI_INTERNAL_TOKEN" -H "Content-Type: application/json" \
      -d '{"documentId":"ledger-2026-11","source":"ledger.csv","docType":"ledger","lines":true}'
    # -> {"jobId":"...","status":"queued",...}   then poll GET /jobs/{jobId}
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
(`QAECHI_SOURCE_URL`, or `QAECHI_SOURCE_S3`). The service reads the file itself; you send a name,
not bytes. Every call except `/health` sends the `X-Internal-Token` header. See the
[HTTP API](api.md) for every field.

### Sources in S3

If your files are in AWS S3 or an S3-compatible store (MinIO, Cloudflare R2, Supabase Storage),
install the `s3` extra and point the service at a bucket and an optional prefix:

```bash
pip install "qaechi-parser[server,parse,s3]"
QAECHI_SOURCE_S3=s3://my-bucket/inbox            # source "2026/a.pdf" → key inbox/2026/a.pdf
QAECHI_S3_ENDPOINT_URL=http://minio:9000         # only for stores other than AWS S3
```

Credentials come from the standard AWS chain: `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`, a
profile, or the IAM role of the machine or pod. The service only reads (`s3:GetObject`). A missing
key fails the job with `source not found`, and `QAECHI_SOURCE_MAX_MB` (default 100) applies as for
the other sources. When `QAECHI_SOURCE_S3` is set it is used instead of `QAECHI_SOURCE_URL` and
`QAECHI_SOURCE_DIR`.

## Read the result

Every value carries its evidence. Click the numbers for what each field means.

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

1.  How it was read: `parser`, `llm`, or `stub` (no source or no model configured; every value is `null`).
2.  A second check on the result: `yes`, `no` or `unknown`. Treat it as a signal, not a guarantee.
3.  Numbers come back as numbers: `(5000)` becomes `-5000`, `1,200,000` becomes `1200000`.
4.  The exact text the value was read from, and its page. Show it next to the value in your UI.
5.  `null` means **no evidence was found**. It is never a guess. Route it to review, do not store it as zero.
6.  Quotes the model gave that are not in the document. Anything listed here needs a human.
7.  What the parser could not read, such as pages with no text (a scan without OCR).

## When something goes wrong

| You see | Why | What to do |
|---|---|---|
| `401` | Missing or wrong `X-Internal-Token` | Send the same token the service was started with |
| `500` with "QAECHI_INTERNAL_TOKEN is not set" | The service has no token configured | Set `QAECHI_INTERNAL_TOKEN` on the service |
| `422` | The request body does not match the schema | Check field names (camelCase) and that `source` and `docType` are set |
| `404` on `/jobs/{id}` or `/results/{id}` | Unknown ID, or the service restarted | Results live in memory by default; see *Before production* |
| Job `status: failed` | The file was missing, unreadable, or a layout did not match | Read `error` on the job; fix the file or the `docType` |
| Every value is `null`, `route: stub` | No source folder or no model configured | Set `QAECHI_SOURCE_DIR`, and a model for free-form documents |
| Java: `400` or `422` with an empty body | The JDK HTTP client asked the server to upgrade to HTTP/2 | Build the client with `HttpClient.Version.HTTP_1_1`, as the sample does |
| Poll never finishes | A large document | Keep polling with a deadline; jobs stop at `QAECHI_JOB_TIMEOUT_SECONDS` |

## Before production

<div class="grid cards" markdown>

-   :material-shield-lock:{ .lg .middle } **Security**

    ---

    Bind the service to loopback or a private network; anyone with the token can read documents
    in its source folder. Keep the token in a secret store, rotate it, and leave `/docs` off.

-   :material-database:{ .lg .middle } **State**

    ---

    Jobs and results are kept **in memory** by default and are lost on restart. Copy each result
    into your own database as soon as the job succeeds, or plug in a persistent `Store`.

-   :material-heart-pulse:{ .lg .middle } **Health**

    ---

    `GET /health` needs no token and reports the version, source backend, model and parsers.
    Point your load balancer and monitoring at it.

-   :material-pin:{ .lg .middle } **Versions and models**

    ---

    Pin the release tag and the model ID (`QAECHI_LLM_MODEL`), and re-run your own samples before
    changing either. See [Choosing an LLM](models.md).

</div>

[한국어](ko/use-from-your-app.md)
