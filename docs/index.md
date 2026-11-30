---
title: qaechi-parser
description: qaechi-parser parses unstructured documents (PDF, PPTX, XLSX, CSV, text) into structured data and returns each value with the exact quote and page it came from. Open source, Apache-2.0.
template: home.html
hide: [navigation, toc, path]
---

<div class="qaechi-stats" role="list" aria-label="Benchmarks">
<div class="qaechi-stat" role="listitem">
<span class="qaechi-stat__kicker">PPTX text</span>
<span class="qaechi-stat__num">100%</span>
<span class="qaechi-stat__label">of slide text recovered, incl. groups, tables, charts and notes</span>
<span class="qaechi-cmp">
<span class="qaechi-cmp__row is-ours"><span class="qaechi-cmp__name">qaechi</span><span class="qaechi-cmp__track"><span style="--v: 100%"></span></span><b>100%</b></span>
<span class="qaechi-cmp__row"><span class="qaechi-cmp__name">naive</span><span class="qaechi-cmp__track"><span style="--v: 11%"></span></span><b>11%</b></span>
</span>
</div>
<div class="qaechi-stat" role="listitem">
<span class="qaechi-stat__kicker">Tables</span>
<span class="qaechi-stat__num">100%</span>
<span class="qaechi-stat__label">of tables kept whole with their header</span>
<span class="qaechi-cmp">
<span class="qaechi-cmp__row is-ours"><span class="qaechi-cmp__name">qaechi</span><span class="qaechi-cmp__track"><span style="--v: 100%"></span></span><b>100%</b></span>
<span class="qaechi-cmp__row"><span class="qaechi-cmp__name">naive</span><span class="qaechi-cmp__track"><span style="--v: 22%"></span></span><b>22%</b></span>
</span>
</div>
<div class="qaechi-stat" role="listitem">
<span class="qaechi-stat__kicker">Invented quotes</span>
<span class="qaechi-stat__num">100%</span>
<span class="qaechi-stat__label">flagged by the verbatim check against the source</span>
<span class="qaechi-cmp">
<span class="qaechi-cmp__row is-ours"><span class="qaechi-cmp__name">qaechi</span><span class="qaechi-cmp__track"><span style="--v: 100%"></span></span><b>100%</b></span>
<span class="qaechi-cmp__row"><span class="qaechi-cmp__name">naive</span><span class="qaechi-cmp__track"><span style="--v: 0%"></span></span><b>0%</b></span>
</span>
</div>
<div class="qaechi-stat qaechi-stat--zero" role="listitem">
<span class="qaechi-stat__kicker">Fixed layouts</span>
<span class="qaechi-stat__num">0 <small>tokens</small></span>
<span class="qaechi-stat__label">sent to an LLM: a registered parser reads the file directly</span>
<span class="qaechi-cmp">
<span class="qaechi-cmp__row is-ours"><span class="qaechi-cmp__name">confidence</span><span class="qaechi-cmp__track"><span style="--v: 100%"></span></span><b>1.0</b></span>
<span class="qaechi-cmp__row"><span class="qaechi-cmp__name">API key</span><span class="qaechi-cmp__track"><span style="--v: 0%"></span></span><b>none</b></span>
</span>
</div>
</div>

<p class="qaechi-footnote"><span>Benchmark</span> Seeded synthetic corpus, one rule isolated per metric; &ldquo;naive&rdquo; is plain text extraction.
<a href="https://github.com/qaechi/qaechi-parser#benchmarks">Method and reproduction &rarr;</a></p>

<section class="qaechi-section qaechi-quick" markdown>

<header class="qaechi-head" markdown>

## Start in 30 seconds { #start }

<p class="qaechi-head__lead">The built-in ledger parser needs no API key. Swap in your own document and fields when you are ready.</p>

</header>

=== "CLI"

    ```bash
    pip install "qaechi-parser[parse] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7"
    qaechi-parser parse ledger.csv --doc-type ledger
    ```

=== "Python"

    ```python
    import qaechi.parser as qp

    result = qp.parse("ledger.csv", "ledger", lines=True)
    print(result.total.value, result.total.provenance.quote)   # 1225000  Total |  | 1225000
    ```

=== "HTTP"

    ```bash
    pip install "qaechi-parser[parse,server] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7"
    QAECHI_INTERNAL_TOKEN=dev QAECHI_SOURCE_DIR=./docs qaechi-parser serve
    curl -X POST localhost:3100/jobs -H "X-Internal-Token: dev" -H "Content-Type: application/json"          -d '{"documentId":"l-1","source":"ledger.csv","docType":"ledger","lines":true}'
    ```

[All languages: Python, Node.js, TypeScript, Java :octicons-arrow-right-24:](use-from-your-app.md)

</section>

<section class="qaechi-section" markdown>

<header class="qaechi-head" markdown>

## Unstructured in, structured out, nothing guessed { #why }

<p class="qaechi-head__lead">Most business knowledge lives in contracts, invoices, decks and ledgers. A parser that drops a hidden sheet, splits a table from its header or lets the model &ldquo;fix&rdquo; a number looks fine until a total is wrong. qaechi-parser has one goal: <strong>parse unstructured data accurately, and show the proof.</strong></p>

</header>

<div class="qaechi-pillars" markdown>
<div class="qaechi-pillar" markdown>
<span class="qaechi-pillar__step">01</span>

### Read everything

Every sheet (hidden ones too), every slide shape, grouped text, chart values and speaker notes.
Nothing is skipped silently; what was truncated is counted.

</div>
<div class="qaechi-pillar" markdown>
<span class="qaechi-pillar__step">02</span>

### Keep the structure

Tables are never split from their header. Chunks respect a size budget without cutting a row,
so the model sees data the way the document laid it out.

</div>
<div class="qaechi-pillar" markdown>
<span class="qaechi-pillar__step">03</span>

### Prove every value

Each value carries `quote`, `page` and `chunkId`. Quotes are matched verbatim against the
source; misses are listed in `quoteCheck.notInSource`, never hidden.

</div>
</div>

</section>

<section class="qaechi-section" markdown>

<header class="qaechi-head" markdown>

## A value, and where it came from { #demo }

<p class="qaechi-head__lead">qaechi-parser <strong>proposes</strong> values with evidence. Your ERP, review queue or agent decides what to accept.</p>

</header>

<div class="qaechi-demo qaechi-evidence" data-evidence>
<div class="qaechi-panel">
<div class="qaechi-panel__bar"><span>Source</span><code>contract.pdf</code><span class="qaechi-panel__meta">page 3</span></div>
<blockquote class="qaechi-src">
<p>The Customer shall pay a monthly service fee of
<span class="qaechi-ev" data-ev="fee" tabindex="0">KRW 1,200,000</span> starting on
<span class="qaechi-ev" data-ev="start" tabindex="0">1 March 2026</span>.
The deposit is set out in Schedule B.</p>
</blockquote>
</div>
<div class="qaechi-panel">
<div class="qaechi-panel__bar"><span>Result</span><code>Extraction</code><span class="qaechi-panel__meta">grade: yes</span></div>
<pre class="qaechi-json"><code>"fee": {
  <span class="qaechi-ev" data-ev="fee" tabindex="0">"value": 1200000</span>,
  "provenance": { "page": 3, "quote": "KRW 1,200,000" }
},
"start": {
  <span class="qaechi-ev" data-ev="start" tabindex="0">"value": "2026-03-01"</span>,
  "provenance": { "page": 3, "quote": "1 March 2026" }
},
"deposit": { <span class="qaechi-ev qaechi-ev--null" data-ev="none" tabindex="0">"value": null</span>, "provenance": null }</code></pre>
</div>
</div>

<p class="qaechi-hint" data-evidence-hint>Point at a value, or at the highlighted text, to see its evidence. <code>deposit</code> has no evidence in this page, so it comes back <code>null</code> instead of a guess.</p>

</section>

<section class="qaechi-section" markdown>

<header class="qaechi-head" markdown>

## Where it fits { #use-cases }

<p class="qaechi-head__lead">Documents where a wrong number costs money, and someone has to be able to check it.</p>

</header>

<div class="grid cards" markdown>

-   :material-music-note:{ .lg .middle } **Royalty statements**

    ---

    Publisher and society statements in PDF and XLSX: works, periods, gross and net amounts, each
    traced to its row, ready for settlement.

-   :material-receipt-text:{ .lg .middle } **Invoices and ledgers**

    ---

    Line items and totals with the sign and the thousands separators read correctly; fixed
    layouts take a plugin and cost zero tokens.

-   :material-file-sign:{ .lg .middle } **Contracts**

    ---

    Parties, fees, dates and terms from free-form text, with the clause each value came from for
    legal review.

</div>

</section>

<section class="qaechi-section" markdown>

<header class="qaechi-head" markdown>

## One pipeline, two routes { #pipeline }

<p class="qaechi-head__lead">Fixed layouts take the parser route: read directly, zero tokens. Everything else takes the LLM route, and every value it returns is checked against the source before it is saved.</p>

</header>

<ol class="qaechi-steps">
  <li><strong>Route</strong><span>A registered parser wins for fixed layouts; otherwise the LLM route.</span></li>
  <li><strong>Load</strong><span>PDF, PPTX, XLSX, CSV, TXT and MD into text with page anchors.</span></li>
  <li><strong>Chunk</strong><span>Table-safe chunks within the size budget.</span></li>
  <li><strong>Extract</strong><span>Structured output with a quote for every value.</span></li>
  <li><strong>Verify</strong><span>Each quote matched verbatim against the source.</span></li>
  <li><strong>Grade</strong><span>Groundedness <code>yes</code> / <code>no</code> / <code>unknown</code>, never optimistic.</span></li>
</ol>

[Read the parsing rules :octicons-arrow-right-24:](parsing-rules.md)

</section>

<section class="qaechi-section" markdown>

<header class="qaechi-head" markdown>

## What you can rely on { #features }

<p class="qaechi-head__lead">Defaults chosen for systems that post numbers, not for demos.</p>

</header>

<div class="grid cards" markdown>

-   :material-marker:{ .lg .middle } **Provenance on every value**

    ---

    `quote`, `page` and `chunkId` for each field and line item, ready for a review UI.

-   :material-table-check:{ .lg .middle } **Lossless loading**

    ---

    Hidden sheets, grouped shapes, charts and notes. A table never loses its header.

    [:octicons-arrow-right-24: Parsing rules](parsing-rules.md)

-   :material-puzzle-check:{ .lg .middle } **Deterministic parsers first**

    ---

    Fixed layouts go to plugins that read the file directly: zero tokens, confidence 1.0.

-   :material-shield-check:{ .lg .middle } **Safe by default**

    ---

    Stub mode with no keys, loopback bind, constant-time token check, path traversal blocked.

    [:octicons-arrow-right-24: HTTP API](api.md)

</div>

</section>

<section class="qaechi-section" markdown>

<header class="qaechi-head" markdown>

## How it compares { #compare }

<p class="qaechi-head__lead">The same LLM can sit behind each approach. What changes is what you can prove afterwards.</p>

</header>

| | LLM prompt only | OCR + hand-written rules | **qaechi-parser** |
|---|---|---|---|
| Evidence for each value | Usually none | Position, no quote check | **Quote and page, checked verbatim** |
| When unsure | Often guesses | Rule fails or misreads | **`null`, routed to review** |
| Tables, hidden sheets, slide notes | Depends on the text you pass | Per layout | **Read losslessly, tables kept whole** |
| Fixed layouts | Tokens on every file | Zero tokens | **Zero tokens via plugins** |
| Free-form documents | Yes | No | **Yes, with an OpenAI-compatible model that supports tools** |

</section>

<section class="qaechi-section" markdown>

<header class="qaechi-head" markdown>

## Part of qaechi { #qaechi }

<p class="qaechi-head__lead">qaechi-parser is the first module of qaechi, an open-source stack for turning documents into data that small teams can trust.</p>

</header>

<ol class="qaechi-modules">
  <li class="is-live"><strong>parser</strong><span>Evidence-first extraction</span><em>Available</em></li>
  <li><strong>rag</strong><span>Answers that cite the same evidence</span><em>Planned</em></li>
  <li><strong>batch</strong><span>Large document sets, retries and reports</span><em>Planned</em></li>
  <li><strong>stream</strong><span>Event streaming of extraction results</span><em>Planned</em></li>
  <li><strong>security</strong><span>Access control and masking for sensitive fields</span><em>Planned</em></li>
</ol>

</section>

<div class="qaechi-cta" markdown>
<div class="qaechi-cta__copy" markdown>

## Try it in a minute { #try }

Parse a ledger with the built-in parser. No API key needed.

[Getting started :octicons-arrow-right-24:](getting-started.md){ .md-button .md-button--primary }
[Ask a question :material-forum:](community/index.md){ .md-button }

</div>
<div class="qaechi-cta__code" markdown>

```bash
pip install "qaechi-parser[parse] @ git+https://github.com/qaechi/qaechi-parser@qaechi-parser-v1.2.7"
qaechi-parser parse examples/ledger.csv --doc-type ledger
```

</div>
</div>
