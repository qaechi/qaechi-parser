---
title: Observability
description: qaechi-parser exports OpenTelemetry metrics and traces for throughput, latency and evidence quality. Turn it on with one extra and one environment variable, or run the ready-made Lite stack with Grafana.
---

# Observability

qaechi-parser reports **how much it parses, how fast, and how well**: throughput and latency per
pipeline step, and the share of values that came back with verified evidence. It uses
OpenTelemetry, so any OTLP backend works: Grafana (VictoriaMetrics, Prometheus, Tempo), Elastic,
Datadog, Honeycomb, AWS CloudWatch.

!!! tip "Fastest way to see it"
    [qaechi-stack](https://github.com/qaechi/qaechi-stack) starts qaechi-parser with VictoriaMetrics,
    Tempo and a provisioned Grafana dashboard in one command.

## Turn it on

```bash
pip install "qaechi-parser[parse,server,otel]"
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318     # your collector
qaechi-parser serve
```

Telemetry is **off** unless the `otel` extra is installed and an OTLP endpoint is set. It works the
same in the library (`qp.parse(...)`) and in the HTTP service.

| Variable | Purpose |
|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | One collector for metrics and traces (OTLP over HTTP) |
| `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT`, `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | Separate endpoints, e.g. VictoriaMetrics and Tempo directly |
| `OTEL_SERVICE_NAME` | Service name in your backend (default `qaechi-parser`) |
| `OTEL_METRIC_EXPORT_INTERVAL` | Milliseconds between metric exports (SDK default 60000) |
| `QAECHI_OTEL` | `on` to use SDK defaults without an endpoint variable, `off` to force it off |

All standard `OTEL_*` variables of the OpenTelemetry Python SDK apply.

## Metrics

Names as they appear in Prometheus-compatible backends.

| Metric | Labels | Answers |
|---|---|---|
| `qaechi_jobs_total` | `doc_type`, `status` | How many jobs, how many failed |
| `qaechi_job_duration_seconds` (histogram) | `doc_type`, `status` | p50 and p95 job time |
| `qaechi_step_duration_seconds` (histogram) | `step` | Which pipeline step is the bottleneck |
| `qaechi_values_total` | `doc_type`, `evidence` | Values with `verified` quotes, `unverified` ones, and `missing` (`null`) |
| `qaechi_quotes_not_in_source_total` | `doc_type` | Quotes the model gave that are not in the document. Should stay at 0 |
| `qaechi_results_total` | `doc_type`, `groundedness` | Results graded `yes`, `no` or `unknown` |
| `qaechi_queue_messages_total` | `outcome` | [Queue mode](queue-mode.md) workers: `processed`, `duplicate` (redelivery skipped), `dlq`, `gave_up` |
| `qaechi_cache_lookups_total` | `outcome` | [Result cache](caching-and-rate-limits.md#result-cache): `hit`, `miss`, `error` |
| `qaechi_llm_throttled_total` | `call`, `reason` | Model calls that waited for the [rate limit](caching-and-rate-limits.md#rate-limit-for-model-calls) (`limit`) or after a provider 429 (`429`) |
| `qaechi_llm_throttle_wait_seconds` (histogram) | `call`, `reason` | How long those calls waited |
| `qaechi_llm_tokens_total` | `call`, `provider`, `model`, `type` | Tokens the model server counted, `type` `input` or `output`. Calls that failed count too |
| `qaechi_llm_call_duration_seconds` (histogram) | `call`, `provider`, `model` | Time of each model call that succeeded, not counting waits for a limit |
| `qaechi_security_hidden_total` | `reason` | Characters left out (or, with `report`, found) because no one can see them: `white`, `tiny`, `off_page`, `invisible`, `covered`, `hidden_format` |
| `qaechi_security_masked_total` | `kind`, `stage` | ID numbers replaced before a model call (`stage` `model`), distinct per document: `rrn`, `brn`, `card`, ... |
| `qaechi_security_instructions_total` | | Pages whose visible text addresses the model |

The quality metrics are what set this apart: change a model or a prompt and you see at once whether
the share of verified values drops.

## Traces

Every job is a trace named `qaechi.job`, with one child span per pipeline step
(`qaechi.step.fetch`, `qaechi.step.load`, ... `qaechi.step.save`). Attributes carry the document ID
and document type, so you can find the slow or failed document and see which step took the time.

```mermaid
gantt
  dateFormat X
  axisFormat %Ls
  title One job as a trace
  section qaechi.job
  fetch   :0, 40
  load    :40, 420
  chunk   :420, 470
  extract :470, 3900
  grade   :3900, 5200
  save    :5200, 5240
```

## Logs

Logs are plain text by default. Set `QAECHI_LOG_FORMAT=json` for one JSON object per line with
[ECS](https://www.elastic.co/docs/reference/ecs) field names, ready for Elasticsearch, Loki or any
log shipper. Every line of a job carries its IDs, and the trace and span IDs when tracing is on, so
a log line leads to its trace:

```json
{"@timestamp": "2026-12-05T08:00:01.512Z", "log.level": "info", "log.logger": "qaechi.parser.pipeline",
 "message": "job 7f3c... finished in 2.1s", "service.name": "qaechi-parser", "service.version": "2.7.0",
 "process.pid": 12, "trace.id": "4bf92f35...", "span.id": "00f067aa...", "job.id": "7f3c...",
 "document.id": "inv-001", "run.id": "nightly-2026-12-05"}
```

| Variable | Default | Description |
|---|---|---|
| `QAECHI_LOG_FORMAT` | `text` | `json` for one JSON object per line |
| `QAECHI_LOG_LEVEL` | `info` for the worker, `warning` for the other commands (`-v`: `info`) | `debug`, `info`, `warning` or `error` |

Logs go to stderr. With JSON logs, the HTTP server's access lines use the same format. Logs never
contain document text, extracted values or quotes: only IDs, counts, timings and error types.

## Example queries

```promql
# Jobs per minute by document type
sum by (doc_type) (rate(qaechi_jobs_total[5m])) * 60

# p95 per pipeline step
histogram_quantile(0.95, sum by (le, step) (rate(qaechi_step_duration_seconds_bucket[5m])))

# Share of values with verified evidence, per document type
sum by (doc_type) (rate(qaechi_values_total{evidence="verified"}[1h]))
  / sum by (doc_type) (rate(qaechi_values_total[1h]))
```

[한국어](ko/observability.md)
