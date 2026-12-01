---
date: 2026-11-29
slug: qaechi-parser-1-2
og_title: "qaechi-parser 1.2: lossless loading, table-safe chunks"
description: qaechi-parser 1.2 recovers 100% of PPTX text, keeps every table whole and sends 78% less XLSX text to the LLM.
authors: [taeyong]
---

# qaechi-parser 1.2: lossless loading and table-safe chunking

qaechi-parser 1.2 changes how PPTX and XLSX files are loaded and how pages are cut into chunks.

<!-- more -->

![Benchmark](../../assets/benchmark.png#only-light)
![Benchmark](../../assets/benchmark-dark.png#only-dark)

| Metric | Naive | v1.1 | **v1.2** |
|---|---:|---:|---:|
| PPTX text recovered | 11% | 70% | **100%** |
| Tables kept whole with their header | 22% | 100% | **100%** |
| Chunks within the 1,000-char budget | 100% | 0% | **100%** |
| Genuine quotes matched despite formatting | 100% | 75% | **100%** |

See [What's new](../../versions/index.md#v1-2-0) for the upgrade notes.
