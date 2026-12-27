---
title: Choosing an LLM
description: How to point qaechi-parser at a local model, Gemini, OpenAI, Claude or Azure OpenAI, what each option costs, and which one to pick for your documents and domain. Free options first.
---

# Choosing an LLM

Pick a model for free-form documents. Start with the recommendation below and step up only if values
come back `null`.

!!! tip "Our default advice"
    Start **free**: a local model through Ollama when the documents are private, or the
    Gemini API free tier when they are not. Move to a paid model only when an evaluation on
    *your* documents shows the free one missing values.

## How the model is set

Run `qaechi-parser doctor` after any change below. It checks the server, the key and the model
without sending a prompt, says what to fix, and exits with code 2 when something fails:

```text
LLM        ok    ollama  qwen3.8:27b  256K context, thinking off
Retrieval  off
Masking    off
Source     ok    local
Cache      off
Rate       off
```

`QAECHI_LLM_PROVIDER` picks how qaechi-parser talks to the model:

| Provider | Talks to | Use it for |
|---|---|---|
| `openai` (default) | Any server with the **OpenAI Chat Completions API and tool (function) calling**: OpenAI, Gemini, vLLM, LM Studio | Cloud models, and local servers other than Ollama |
| `ollama` | Ollama's own API | Local models through Ollama. It sizes the context to each document, so a long document is never cut without notice |
| `anthropic` | Claude, through the Anthropic SDK | Claude models. Answers are held to the JSON schema by the API |
| `azure` | Azure OpenAI | OpenAI models under an Azure contract. `QAECHI_LLM_MODEL` is the deployment name |

With `openai`, three environment variables choose the server and the model:

| Variable | What it does | Default |
|---|---|---|
| `OPENAI_API_KEY` | Turns model-based extraction on. Use the provider's key; a local server accepts any non-empty value. | *(unset: stub mode)* |
| `OPENAI_BASE_URL` | Sends requests to another OpenAI-compatible server instead of OpenAI. | `https://api.openai.com/v1` |
| `QAECHI_LLM_MODEL` | Model ID on that server. | `gpt-4o-mini` |

Related settings: `QAECHI_LLM_TIMEOUT_SECONDS` (120), `QAECHI_LLM_MAX_RETRIES` (2) and
`QAECHI_LLM_MAX_INPUT_CHARS` (200,000; longer input fails instead of being cut). To stay under
your provider's requests and tokens per minute, see [Caching and rate limits](caching-and-rate-limits.md).

What qaechi-parser asks of the model:

- **Tool calling.** With `openai` and `azure`, extraction and grading use structured output through function calling, so the model must support tools. `ollama` and `anthropic` ask for a JSON schema instead. Ollama does not show that schema to the model, so with `ollama` the field names and descriptions are also written after the document.
- **`temperature=0`.** Extraction should be repeatable. If a provider rejects the parameter, open an issue with the model ID. Claude is sent no temperature: current Claude models refuse sampling settings.
- **A long enough context.** Without retrieval, the whole document goes in one request.

### Retrieval and embeddings { #embeddings }

Most documents are read more accurately whole. Turn on `QAECHI_RETRIEVE` only for documents
too long for the model's context: it embeds the chunks and sends only the ones that match the
fields. Embeddings have their own settings, so a local chat model can use local embeddings:

| Variable | Default | What it does |
|---|---|---|
| `QAECHI_EMBEDDING_PROVIDER` | `openai` | `openai` (any OpenAI-compatible embeddings API) or `ollama` |
| `QAECHI_EMBEDDING_MODEL` | `text-embedding-3-small`; `bge-m3` with `ollama` | Embedding model |
| `QAECHI_EMBEDDING_DIM` | `768`; `1024` with `ollama` | Vector length. Must match the model; every vector is checked |
| `QAECHI_EMBEDDING_BASE_URL` | `OPENAI_BASE_URL`, or `QAECHI_OLLAMA_URL` with `ollama` | Embeddings server, when it differs from the chat server |
| `QAECHI_EMBEDDING_API_KEY` | `OPENAI_API_KEY` | Key for that server |

For local models, `bge-m3` (1.2 GB, 1024 dimensions) reads Korean and other languages well and
runs on a CPU:

```bash
ollama pull bge-m3
export QAECHI_RETRIEVE=on
export QAECHI_EMBEDDING_PROVIDER=ollama
qaechi-parser doctor     # Retrieval  ok  ollama  bge-m3  1024 dimensions, matches QAECHI_EMBEDDING_DIM
```

- A vector of another length fails the call with the value to set, instead of filling the index with vectors that cannot be compared. Changing the model or the dimension means indexing again.
- With `QAECHI_LLM_PROVIDER=ollama` and embeddings left at the default, retrieval stays off, so the chunks are not sent to a cloud API. Set `QAECHI_EMBEDDING_PROVIDER=ollama`, or `=openai` if sending them is acceptable.
- English-first embedding models such as `nomic-embed-text` are reported to do much worse on Korean text.
- qaechi-sink can store evidence vectors from the same Ollama server: `QAECHI_SINK_EMBEDDING_URL=http://localhost:11434/v1`, `QAECHI_SINK_EMBEDDING_MODEL=bge-m3`, `QAECHI_SINK_EMBEDDING_DIM=1024`.

## Recipes

=== "Local (Ollama), free"

    Nothing leaves your machine. Needs a GPU or Apple Silicon with enough memory for the model.

    ```bash
    ollama pull qwen3.8:27b           # 18 GB download, 256K context
    export QAECHI_LLM_PROVIDER=ollama # no key needed; qwen3.8:27b is the default model
    qaechi-parser doctor              # server, model and context, before the first document
    qaechi-parser parse contract.pdf --doc-type contract
    ```

    | Setting | Default | What it does |
    |---|---|---|
    | `QAECHI_LLM_MODEL` | `qwen3.8:27b` | Any model you pulled. `gemma4:12b` for 12 to 16 GB, `gemma4:e4b` on CPU only |
    | `QAECHI_OLLAMA_URL` | `http://localhost:11434` | Where Ollama runs. From Docker Desktop: `http://host.docker.internal:11434` |
    | `QAECHI_OLLAMA_MAX_CTX` | the model's maximum | Largest context to ask for, in tokens. Lower it when GPU memory runs out |
    | `QAECHI_OLLAMA_KEEP_ALIVE` | `10m` | How long the model stays loaded after a call. Longer for batch runs |
    | `QAECHI_OLLAMA_CONCURRENCY` | `1` | Calls each process sends at a time; the rest wait. See [Ollama limits](caching-and-rate-limits.md#ollama) |
    | `QAECHI_LLM_THINK` | `off` | `on`, or a level such as `low` or `high`, for models that can reason first. Slower |

    Each request asks Ollama for a context that fits the document. If Ollama still fills the
    whole context, which means it dropped part of the document, the request is sent again with
    twice the context; at the cap it fails with `source_too_large` instead of returning a
    partial result. An answer that does not match the requested format is tried once more,
    then fails with `upstream_error`.

    vLLM and LM Studio, and Ollama's own `/v1` address, work through the default `openai`
    provider with `OPENAI_BASE_URL`. Through `/v1` Ollama keeps its default context, so long
    documents can lose their first pages; prefer `QAECHI_LLM_PROVIDER=ollama`.

=== "Gemini API free tier"

    No card needed. Create a key in [Google AI Studio](https://aistudio.google.com/).

    ```bash
    export OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
    export OPENAI_API_KEY=$GEMINI_API_KEY
    export QAECHI_LLM_MODEL=gemini-3.5-flash-lite   # or gemini-3.8-flash
    ```

    !!! danger "Free tier data is used to improve Google's products"
        Google's pricing page marks free-tier content as *used to improve our products*;
        paid-tier content is not. Do not send contracts, personal data or anything under
        NDA through the free tier. Turn on billing, or run locally, for those.

=== "OpenAI (paid)"

    ```bash
    export OPENAI_API_KEY=sk-...
    export QAECHI_LLM_MODEL=gpt-6-luna     # cheapest current model
    ```

    Leave `OPENAI_BASE_URL` unset.

=== "Claude (paid)"

    ```bash
    pip install "qaechi-parser[llm]"          # includes the Anthropic SDK
    ant auth login                            # or: export ANTHROPIC_API_KEY=...
    export QAECHI_LLM_PROVIDER=anthropic      # claude-opus-5-5 is the default model
    export QAECHI_LLM_MODEL=claude-sonnet-5-5 # balanced cost; claude-haiku-5-5 for volume
    qaechi-parser doctor                      # LLM  ok  anthropic  claude-sonnet-5-5  effort low
    ```

    | Setting | Default | What it does |
    |---|---|---|
    | `QAECHI_LLM_EFFORT` | `low` | How much Claude thinks before it answers: `low`, `medium`, `high`, `xhigh` or `max`. Higher costs more output tokens |
    | `QAECHI_LLM_MAX_TOKENS` | `16000` | Longest answer. An answer cut at this limit fails with `upstream_error` instead of being saved |
    | `ANTHROPIC_BASE_URL` | Anthropic's API | A gateway in front of the API |

    The answer is held to the extraction schema by the API (JSON output format), not by tool
    calling. A request Claude declines fails with `upstream_error` and the refusal category.
    On models that offer it (Opus 5 and 5.5, Sonnet 5.5, Fable 5.1 and 5.2), the API first retries a declined
    request on the model Anthropic recommends for it; the model that answered is logged.

    Claude on Amazon Bedrock, Google Vertex AI and Microsoft Foundry is not supported yet.

=== "Azure OpenAI (paid)"

    ```bash
    export QAECHI_LLM_PROVIDER=azure
    export AZURE_OPENAI_ENDPOINT=https://my-resource.openai.azure.com
    export AZURE_OPENAI_API_KEY=...
    export OPENAI_API_VERSION=2025-04-01-preview
    export QAECHI_LLM_MODEL=extract-prod   # the deployment name, not the model name
    qaechi-parser doctor
    ```

    `doctor` checks the address and the key. Azure does not list deployments to a key, so a
    wrong deployment name shows on the first document as `upstream_error`.

## Grade with a stronger model { #grade-model }

Every extraction is graded: a second call reads the values with their quotes and the source, and
answers whether the source supports them (`groundedness`). The grade input is short, so the
grade can go to a stronger paid model while extraction stays local and free:

```bash
export QAECHI_LLM_PROVIDER=ollama              # extraction: local, free
export QAECHI_GRADE_PROVIDER=anthropic         # grading: Claude
export QAECHI_GRADE_MODEL=claude-sonnet-5-5
qaechi-parser doctor                           # adds a Grade line for the second model
```

| Variable | Default | What it does |
|---|---|---|
| `QAECHI_GRADE_PROVIDER` | `QAECHI_LLM_PROVIDER` | Provider for the grade |
| `QAECHI_GRADE_MODEL` | `QAECHI_LLM_MODEL` with the same provider, else that provider's default | Model for the grade |

- The grade model sees the source text, so it needs the same data agreement as extraction. A
  separate grade sends each document's text to that provider.
- `QAECHI_MASK_FOR_MODEL=external` replaces ID numbers before text goes to an external model and
  puts them back in the answer. With local extraction and a paid grade, only the grade is covered.
- A `no` from the grade sends the document through extraction once more with the full text, so
  the grade model is part of the [cache key](caching-and-rate-limits.md): changing it does not
  return results graded by the old one.
- `/health` shows `grade_provider` and `grade_model`. Metrics label each call with its provider
  and model, so the grade's cost shows on its own.

## The options compared

Prices are standard-tier USD per 1M tokens, input / output, from the providers' pricing
pages in **November 2026**. They change often; check
[OpenAI](https://developers.openai.com/api/docs/pricing),
[Claude](https://platform.claude.com/docs/en/about-claude/pricing) and
[Gemini](https://aistudio.google.com/docs/pricing) before you budget.

| Option | Example models | Cost | Strengths | Trade-offs |
|---|---|---|---|---|
| **Local, open weights** | `qwen3.8:27b`, `nemotron-3.5-lightning` (Ollama) | Free (your hardware) | Documents never leave the machine; no rate limits; no per-token bill | Needs ~20 GB+ of GPU/unified memory for good models; slower on CPU; quality below frontier models on messy layouts |
| **Gemini free tier** | `gemini-3.5-flash-lite`, `gemini-3.8-flash` | Free, rate-limited | Strong quality for free; long context; zero setup beyond a key | Content used to improve Google's products; per-project rate limits; models and quotas change without notice |
| **Low-cost paid** | `gpt-6-luna` ($0.10 / $0.50), `claude-haiku-5-5` ($0.10 / $0.50), `gemini-3.5-flash-lite` paid ($0.30 / $2.50), `gpt-4o-mini` ($0.15 / $0.60, current default) | Cents per hundred pages | Cheap at volume; no training on your data; higher rate limits | Can miss values in dense tables or long contracts |
| **Balanced paid** | `gpt-6.1-terra` ($1 / $5), `claude-sonnet-5-5` ($2 / $10), `gemini-3.8-flash` paid ($0.75 / $3.75 until Dec 31, 2026) | Low | Good accuracy on tables and multi-page documents | Costs add up on large batches |
| **High accuracy paid** | `gpt-6.2-sol` ($2 / $10), `claude-opus-5-5` ($4 / $20), `gpt-6.2-astra` ($8 / $40), `claude-fable-5-2` ($8 / $40) | Highest | Best on ambiguous wording, cross-page references and messy scans turned to text | 10 to 80 times the cost of the low-cost tier; slower |

Whatever you pick, qaechi-parser's checks still apply: every quote is matched verbatim against
the source, and each value is held against its own quote. A value with no quote, or one its quote
does not show, is kept with a note in `notes` and lowers `groundedness` to `unknown`. A weaker
model shows up as **more `null`s, more `quoteCheck.notInSource` entries and more notes**, not as
silently wrong numbers.

## Which one for you

### By what your documents contain

| If your documents are | Start with | Why |
|---|---|---|
| **Confidential** (contracts, HR, medical, anything under NDA) | **Local** (Ollama) | Nothing leaves your network. Move to a paid tier only under a data agreement you accept. |
| **Public or non-sensitive** (published reports, marketing decks) | **Gemini free tier** | Best quality for zero cost. |
| **Fixed-layout and repeated** (one bank's statements, one ERP export) | **A parser plugin** | Same answer every time. [Write a plugin](https://github.com/qaechi/qaechi-parser#write-a-parser-plugin). |
| **Scanned images** | **OCR first**, then any model | qaechi-parser reads text layers; pages with no text are listed in `notes`. |

### By domain

| Domain | Typical documents | Recommendation |
|---|---|---|
| **Finance and accounting** | Ledgers, invoices, statements | Parser plugins for recurring layouts. Models: local or `gemini-3.8-flash`; step up to `gpt-6.1-terra` if totals or line items come back `null`. |
| **Legal** | Contracts, amendments, NDAs | Local first. If accuracy is short, grade with a paid model, then extract with one under a data agreement you accept (`claude-sonnet-5-5`, `gpt-6.1-terra` or `gpt-6.2-sol`). Never a free tier. |
| **Healthcare, HR, public sector** | Records with personal data | Local only, unless your compliance team approves a provider. |
| **Sales and marketing** | Decks, proposals, brochures | Gemini free tier; `gpt-6-luna` when you need volume without rate limits. |
| **Operations and logistics** | Spreadsheets, delivery notes, forms | Parser plugins for stable forms; low-cost tier for the rest. |
| **Research and RAG** | Long papers, manuals | Long-context model (Gemini or `qwen3.8:27b`, 256K). Retrieval only for documents longer than the context, with `bge-m3` for local models. |

### By goal

| Goal | Pick |
|---|---|
| Try qaechi-parser today, for free | Gemini free tier with non-sensitive files, or no key at all (stub mode) |
| Keep every document private | Local model through Ollama |
| Lowest cost at high volume | `gpt-6-luna`, or a local model if you own the hardware |
| Highest accuracy on hard documents | `claude-opus-5-5` or `gpt-6.2-sol`; `claude-fable-5-2` or `gpt-6.2-astra` for the hardest cases |
| Local extraction with a stronger check | Extract with Ollama, [grade with a paid model](#grade-model) |
| Reproducible results across months | Pin an exact model ID in `QAECHI_LLM_MODEL` and re-test before you change it |

## Measured: small local models on a CPU { #measured }

Measured on 2026-12-28 on a Windows laptop with an Intel Core Ultra 5 125H, 32 GB of memory and
no GPU in use (Ollama 0.40.26), with 24 synthetic Korean documents: 8 contracts, 8 quotations and
8 tender notices, 18 PDF and 6 HWPX, 131 fields with an answer. One run per model, temperature 0.

| Model | Matches (of 131) | Empty | Wrong | Quotes found in the source | Time per document |
|---|---:|---:|---:|---:|---:|
| `gemma4:e2b` | 129 (98%) | 0 | 3 | 132 / 132 | 44 s |
| `gemma4:e4b` | 131 (100%) | 0 | 1 | 130 / 132 | 78 s |

- `gemma4:e4b` is the better default on CPU. `gemma4:e2b` is about twice as fast; check the
  values that carry a note.
- Wrong counts include a value for a field the document does not have. One quotation states no VAT,
  and both models filled it in: `gemma4:e4b` subtracted two amounts, and that quote is reported in
  `quoteCheck.notInSource`; `gemma4:e2b` returned the total, which is in the source, so no check
  marks it.
- These documents are short and ask for one plain value per field. Where a later clause overrides an
  earlier one, `gemma4:e4b` got 6 of 8 values right in a separate test with 3 documents.
- Up to 2.16.4, Ollama models did not see the field descriptions. The same documents matched 79% and
  94% on 2026-12-13.
- Small models skip keys they are not required to write. The format sent to Ollama therefore
  requires every key (a value can still be `null`). With `quote` optional, as in 2.12.0, the
  same models returned no quote at all and matched 34% and 46%.
- Models of 27B and larger were not measured on this machine; the recipe above recommends them
  by hardware.

## Measure before you switch

Model rankings depend on your documents. Before you pay for a bigger model:

1. Take 20 to 50 real documents and write down the values you expect.
2. Run them through two candidates (for example a local model and `gemini-3.8-flash`).
3. Compare per field: how many values match, how many come back `null`, and how many quotes
   land in `quoteCheck.notInSource`.
4. Compare time and size too. With [telemetry](observability.md) on, `qaechi_llm_call_duration_seconds`
   and `qaechi_llm_tokens_total` show both per provider and model.
5. Pick the cheapest model that meets your bar, and pin it.

[한국어](ko/models.md)
