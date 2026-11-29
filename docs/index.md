---
title: qaechi-parser
description: qaechi-parser parses unstructured documents (PDF, PPTX, XLSX, CSV, text) into structured data and returns each value with the exact quote and page it came from. Open source, Apache-2.0.
template: home.html
hide: [navigation, toc, path]
---

<div class="qaechi-stats" markdown>
<div class="qaechi-stat">
<span class="qaechi-stat__num">100%</span>
<span class="qaechi-stat__label">PPTX text recovered, incl. groups, tables, charts and notes</span>
<span class="qaechi-stat__base">naive baseline 11%</span>
</div>
<div class="qaechi-stat">
<span class="qaechi-stat__num">100%</span>
<span class="qaechi-stat__label">Tables kept whole with their header</span>
<span class="qaechi-stat__base">naive baseline 22%</span>
</div>
<div class="qaechi-stat">
<span class="qaechi-stat__num">100%</span>
<span class="qaechi-stat__label">Invented quotes flagged by the verbatim check</span>
<span class="qaechi-stat__base">naive baseline 0%</span>
</div>
<div class="qaechi-stat">
<span class="qaechi-stat__num">0</span>
<span class="qaechi-stat__label">LLM tokens on fixed layouts (parser route)</span>
<span class="qaechi-stat__base">confidence 1.0</span>
</div>
</div>

<p class="qaechi-footnote">Measured on a seeded synthetic corpus that isolates one rule per metric.
<a href="https://github.com/qaechi/qaechi-parser#benchmarks">Method and reproduction</a></p>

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

<div class="qaechi-demo" markdown>
<div class="qaechi-panel" markdown>
<div class="qaechi-panel__bar"><span>Source</span><code>contract.pdf</code><span class="qaechi-panel__meta">page 3</span></div>

> The Customer shall pay a monthly service fee of
> ==KRW 1,200,000== starting on ==1 March 2026==.

</div>
<div class="qaechi-panel" markdown>
<div class="qaechi-panel__bar"><span>Result</span><code>Extraction</code><span class="qaechi-panel__meta">grade: yes</span></div>

```json
"fee": {
  "value": 1200000,
  "confidence": 0.94,
  "provenance": { "page": 3, "quote": "KRW 1,200,000" }
}
```

</div>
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

<div class="qaechi-cta" markdown>
<div class="qaechi-cta__copy" markdown>

## Try it in a minute { #try }

Parse a ledger with the built-in parser. No API key needed.

[Getting started :octicons-arrow-right-24:](getting-started.md){ .md-button .md-button--primary }
[Ask a question :material-forum:](community/index.md){ .md-button }

</div>
<div class="qaechi-cta__code" markdown>

```bash
pip install "qaechi-parser[parse] @ git+https://github.com/qaechi/qaechi-parser"
qaechi-parser parse examples/ledger.csv --doc-type ledger
```

</div>
</div>
