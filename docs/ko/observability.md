---
title: 관측성
description: qaechi-parser는 처리량, 지연, 근거 품질을 OpenTelemetry 지표와 trace로 내보냅니다. extra 하나와 환경 변수 하나로 켜거나, Grafana가 포함된 Lite 스택을 바로 띄울 수 있습니다.
---

# 관측성

qaechi-parser는 **얼마나 많이, 얼마나 빨리, 얼마나 정확하게** 파싱했는지 알려 줍니다. 파이프라인 단계별
처리량과 지연, 그리고 근거가 확인된 값의 비율입니다. OpenTelemetry를 쓰므로 OTLP를 받는 어떤 백엔드에도
연결됩니다: Grafana(VictoriaMetrics, Prometheus, Tempo), Elastic, Datadog, Honeycomb, AWS CloudWatch.

!!! tip "가장 빨리 보는 방법"
    [qaechi-stack](https://github.com/qaechi/qaechi-stack/blob/main/README.ko.md)은 qaechi-parser와
    VictoriaMetrics, Tempo, 자동 등록된 Grafana 대시보드를 명령 하나로 띄웁니다.

## 켜기

```bash
pip install "qaechi-parser[parse,server,otel]"
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318     # 내 수집기
qaechi-parser serve
```

`otel` extra가 설치되어 있고 OTLP 주소가 설정되어 있을 때만 **켜집니다**. 라이브러리(`qp.parse(...)`)와
HTTP 서비스 모두 같은 방식으로 동작합니다.

| 변수 | 용도 |
|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | 지표와 trace를 한 수집기로 (OTLP over HTTP) |
| `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT`, `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | 신호별로 따로. 예: VictoriaMetrics와 Tempo로 직접 |
| `OTEL_SERVICE_NAME` | 백엔드에 보일 서비스 이름 (기본 `qaechi-parser`) |
| `OTEL_METRIC_EXPORT_INTERVAL` | 지표 전송 주기, 밀리초 (SDK 기본 60000) |
| `QAECHI_OTEL` | `on`: 주소 변수 없이 SDK 기본값 사용, `off`: 강제로 끔 |

OpenTelemetry Python SDK의 표준 `OTEL_*` 변수를 모두 쓸 수 있습니다.

## 지표

Prometheus 호환 백엔드에서 보이는 이름입니다.

| 지표 | 레이블 | 답하는 질문 |
|---|---|---|
| `qaechi_jobs_total` | `doc_type`, `status` | 작업 수, 실패 수 |
| `qaechi_job_duration_seconds` (히스토그램) | `doc_type`, `status` | 작업 시간 p50, p95 |
| `qaechi_step_duration_seconds` (히스토그램) | `step` | 병목이 되는 파이프라인 단계 |
| `qaechi_values_total` | `doc_type`, `evidence` | 인용이 확인된(`verified`) 값, 확인 안 된(`unverified`) 값, 근거 없음(`missing`, `null`) |
| `qaechi_quotes_not_in_source_total` | `doc_type` | 모델이 준 인용 중 원문에 없는 것. 0이어야 정상 |
| `qaechi_results_total` | `doc_type`, `groundedness` | 결과의 등급 `yes`, `no`, `unknown` |
| `qaechi_queue_messages_total` | `outcome` | [큐 모드](queue-mode.md) worker: `processed`, `duplicate`(재전달 건너뜀), `dlq`, `gave_up` |
| `qaechi_cache_lookups_total` | `outcome` | [결과 캐시](caching-and-rate-limits.md): `hit`, `miss`, `error` |
| `qaechi_llm_throttled_total` | `call`, `reason` | [호출 한도](caching-and-rate-limits.md) 때문에(`limit`) 또는 제공사 429 뒤에(`429`) 기다린 모델 호출 |
| `qaechi_llm_throttle_wait_seconds` (histogram) | `call`, `reason` | 그 호출이 기다린 시간 |
| `qaechi_llm_tokens_total` | `call`, `provider`, `model`, `type` | 모델 서버가 센 토큰. `type`은 `input` 또는 `output`이며 실패한 호출도 셉니다 |
| `qaechi_llm_call_duration_seconds` (histogram) | `call`, `provider`, `model` | 성공한 모델 호출 하나에 걸린 시간. 한도 대기는 빼고 잽니다 |
| `qaechi_security_hidden_total` | `reason` | 보이지 않아 뺀(`report`면 찾기만 한) 글자 수. `white`, `tiny`, `off_page`, `invisible`, `covered`, `hidden_format` |
| `qaechi_security_masked_total` | `kind`, `stage` | 모델 호출 전에 바꾼 식별번호 수(`stage`는 `model`). 문서 안에서 같은 번호는 한 번만 셈: `rrn`, `brn`, `card` 등 |
| `qaechi_security_instructions_total` | | 보이는 글자로 모델에게 말을 거는 쪽 수 |

차별점은 품질 지표입니다. 모델이나 프롬프트를 바꾸면 근거가 확인된 값의 비율이 떨어지는지 바로 보입니다.

## Trace

작업 하나가 `qaechi.job` trace 하나이고, 파이프라인 단계마다 하위 span이 붙습니다
(`qaechi.step.fetch`, `qaechi.step.load`, ... `qaechi.step.save`). 문서 ID와 문서 유형이 속성으로
들어 있어서 느리거나 실패한 문서를 찾고 어느 단계에서 시간이 걸렸는지 볼 수 있습니다.

```mermaid
gantt
  dateFormat X
  axisFormat %Ls
  title 작업 하나의 trace
  section qaechi.job
  fetch   :0, 40
  load    :40, 420
  chunk   :420, 470
  extract :470, 3900
  grade   :3900, 5200
  save    :5200, 5240
```

## 로그 { #logs }

기본은 일반 텍스트입니다. `QAECHI_LOG_FORMAT=json`으로 지정하면 한 줄에 JSON 객체 하나를
[ECS](https://www.elastic.co/docs/reference/ecs) 필드 이름으로 남기므로 Elasticsearch, Loki 등 로그 수집기에서
바로 읽습니다. 작업의 모든 줄에 작업 ID가 들어가고, trace가 켜져 있으면 trace ID와 span ID도 들어가서
로그 한 줄에서 해당 trace로 이어집니다.

```json
{"@timestamp": "2026-12-05T08:00:01.512Z", "log.level": "info", "log.logger": "qaechi.parser.pipeline",
 "message": "job 7f3c... finished in 2.1s", "service.name": "qaechi-parser", "service.version": "2.7.0",
 "process.pid": 12, "trace.id": "4bf92f35...", "span.id": "00f067aa...", "job.id": "7f3c...",
 "document.id": "inv-001", "run.id": "nightly-2026-12-05"}
```

| 변수 | 기본값 | 설명 |
|---|---|---|
| `QAECHI_LOG_FORMAT` | `text` | `json`이면 한 줄에 JSON 객체 하나 |
| `QAECHI_LOG_LEVEL` | worker는 `info`, 다른 명령은 `warning`(`-v`면 `info`) | `debug`, `info`, `warning`, `error` |

로그는 stderr로 나갑니다. JSON 로그에서는 HTTP 서버의 접속 로그도 같은 형식으로 남습니다. 로그에는 문서 본문,
추출 값, 인용문을 남기지 않고 ID, 건수, 시간, 오류 유형만 남깁니다.

## 쿼리 예시

```promql
# 문서 유형별 분당 작업 수
sum by (doc_type) (rate(qaechi_jobs_total[5m])) * 60

# 단계별 p95
histogram_quantile(0.95, sum by (le, step) (rate(qaechi_step_duration_seconds_bucket[5m])))

# 문서 유형별 근거 확인 비율
sum by (doc_type) (rate(qaechi_values_total{evidence="verified"}[1h]))
  / sum by (doc_type) (rate(qaechi_values_total[1h]))
```

[English](../observability.md)
