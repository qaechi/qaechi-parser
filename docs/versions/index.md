---
description: What changed between qaechi-parser versions, what was fixed, and how to upgrade.
---

# What's new

Use the version switcher in the header to read the docs for the release you run.
Each release below lists what was **added**, what was **fixed or corrected**, and anything
you need to **change** when upgrading.

## Version comparison

| Capability | 1.0 | 1.1 | 1.2 |
|---|:-:|:-:|:-:|
| Quote + page on every value | :white_check_mark: | :white_check_mark: | :white_check_mark: |
| XLSX: every sheet, hidden sheets too | :white_check_mark: | :white_check_mark: | :white_check_mark: |
| PPTX: grouped shapes, tables, charts, notes | partial | partial | :white_check_mark: |
| Chunks kept within the 1,000-char budget | | | :white_check_mark: |
| Quote match tolerant to full-width digits, NBSP, smart quotes | | | :white_check_mark: |
| XLSX text sent to the LLM (relative to 1.1) | 100% | 100% | **22%** |

## 1.2.0 <span class="badge">latest</span> { #v1-2-0 }

=== "Added"

    - PPTX shapes in reading order, **including shapes inside groups**.
    - PPTX **charts** become a `series | category...` table with their values.
    - Speaker notes after a `[notes]` marker.
    - A page with no text layer is reported in `notes` as `no text on N page(s)`.

=== "Fixed / corrected"

    - Pages mixing prose and a table were kept as one oversized chunk; prose is now split
      while tables stay whole.
    - Genuine quotes failed to match when the source used full-width digits, NBSP or
      typographic quotes. Normalization now covers these, but digits and their order
      must still match exactly.

=== "Upgrade notes"

    !!! warning "Chunk boundaries changed"
        If you cache `chunkId`s, re-index documents after upgrading: the same file now
        produces different (smaller) prose chunks.

## 1.1.0 { #v1-1-0 }

=== "Added"

    - First release published from the release pipeline.

## 1.0.0 { #v1-0-0 }

=== "Added"

    - Evidence-first extraction with `quote`, `page` and `chunkId`.
    - Verbatim quote check (`quoteCheck.notInSource`).
    - Parser plugin registry and built-in `ledger` parser.
    - HTTP API and `qaechi-parser` CLI; stub mode with no keys.

[Full changelog](changelog.md){ .md-button }
