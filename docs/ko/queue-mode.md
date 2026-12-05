---
title: 큐 모드
description: Kafka로 qaechi-parser를 대용량으로 운영합니다. API는 작업을 발행하고, worker 프로세스들이 파싱하며, PostgreSQL이 작업과 결과를 보관하고, 끝난 작업마다 이벤트를 냅니다.
---

# 큐 모드

`qaechi-parser serve` 프로세스 하나가 백그라운드로 파싱하는 방식은 PoC에 충분합니다. 꾸준히 많은 양을
처리하려면 **큐 모드**로 바꾸세요. HTTP API는 작업을 받아 Kafka에 넣기만 하고, worker들이 파싱합니다.

```mermaid
flowchart LR
  app[내 앱] -- POST /jobs --> api[qaechi-parser serve<br/>QAECHI_QUEUE=kafka]
  other[Outbox, 배치 작업,<br/>다른 발행자] -. 작업 메시지 .-> jobs
  api -- 작업 메시지 --> jobs[(qaechi.parse.jobs)]
  jobs --> w1[worker 프로세스 1]
  jobs --> w2[worker 프로세스 2]
  jobs --> wn[worker 프로세스 N]
  w1 & w2 & wn --> db[(PostgreSQL<br/>작업과 결과)]
  api -- GET /jobs, /results --> db
  w1 & w2 & wn -- 결과 이벤트 --> results[(qaechi.parse.results)]
  w1 & w2 & wn -. 읽을 수 없음 .-> dlq[(qaechi.parse.jobs.dlq)]
```

## 켜기

```bash
pip install "qaechi-parser[parse,server,kafka,postgres]"

export QAECHI_DATABASE_URL=postgresql://qaechi:secret@db:5432/qaechi
export QAECHI_KAFKA_BOOTSTRAP_SERVERS=kafka:9092

QAECHI_QUEUE=kafka qaechi-parser serve --host 0.0.0.0     # API
qaechi-parser worker --processes 4                       # 필요한 만큼 복제
```

HTTP API는 그대로입니다. `POST /jobs`는 여전히 작업 ID와 함께 `202`를 돌려주고, `GET /jobs/{id}`와
`GET /results`는 PostgreSQL에서 읽으므로 어느 API 복제본이든 답할 수 있습니다. Kafka가 작업을 받지
못하면 `POST /jobs`는 `503`을 돌려주고 작업을 실패로 기록합니다. 조용히 사라지는 작업은 없습니다.

[qaechi-stack](https://github.com/qaechi/qaechi-stack/blob/main/README.ko.md)의 **Scale 스택**이 Kafka,
PostgreSQL, Grafana 대시보드까지 연결된 상태로 제공합니다.

## 데이터베이스 고르기

작업과 결과는 이미 운영 중인 데이터베이스에 둡니다. URL 스킴으로 고르고 맞는 extra를 설치하면 됩니다.
테이블이나 컬렉션은 처음 시작할 때 만들어집니다.

| 운영 중인 DB | `QAECHI_DATABASE_URL` | Extra |
|---|---|---|
| PostgreSQL 14+, Amazon RDS, Aurora PostgreSQL, Neon, Cloud SQL | `postgresql://user:pass@host:5432/qaechi` | `postgres` |
| Supabase | *Project Settings, Database*의 연결 문자열에 `?sslmode=require`. 직접 연결과 pooler 모두 동작 | `postgres` |
| MySQL 8.4+, MariaDB 11+, Aurora MySQL | `mysql://user:pass@host:3306/qaechi` (관리형 서비스는 `?ssl=true`) | `mysql` |
| MongoDB 7+, MongoDB Atlas, Amazon DocumentDB | `mongodb://user:pass@host:27017/qaechi` 또는 `mongodb+srv://...` | `mongodb` |
| 그 밖의 DB | 작은 `Store` 프로토콜을 구현하고 `qaechi.parser.store.set_store()` 호출 | |

어느 백엔드든 보장은 같습니다. 삽입은 멱등이고, 작업은 원자적으로 선점되므로 다시 전달된 메시지가 두 번
실행되지 않습니다.

## worker 확장 방식

파싱은 CPU를 많이 쓰므로 worker **프로세스** 하나가 Kafka consumer 하나이고, 한 번에 작업 하나를 처리합니다.

```text
동시 처리 작업 수 = 복제본당 프로세스 수 x 복제본 수      (최대 토픽 파티션 수)
```

메시지 키는 `documentId`라서 같은 문서의 작업은 순서가 유지됩니다. 작업 토픽의 파티션 수를 원하는 동시
처리 수 이상으로 잡으세요.

## 전달 보장

전달은 **최소 한 번(at least once)** 이고, worker가 이를 안전하게 만듭니다.

| 상황 | worker의 동작 |
|---|---|
| 새 작업 | 실행하고 결과를 저장한 뒤 결과 이벤트를 발행하고 오프셋을 commit |
| 이미 끝난 작업이 다시 전달됨 | 건너뛰고 commit. 같은 문서를 두 번 파싱하지 않음 |
| 작업 도중 worker가 죽음 | Kafka가 다른 worker에 다시 전달. `QAECHI_WORKER_MAX_ATTEMPTS`번(기본 3) 넘게 전달되면 실패로 기록 |
| 메시지를 읽을 수 없음 | 사유를 `qaechi-error` 헤더에 담아 DLQ 토픽으로 복사한 뒤 commit |
| DB나 Kafka 장애 | commit하지 않고 프로세스 종료. 재시작되면 이어서 처리하고 잃는 메시지 없음 |

파싱 중에 실패한 작업(깨진 파일, 시간 초과)은 상태가 `failed`인 끝난 작업이며 재시도하지 않습니다.

## 어디서든 작업 발행

업무 서비스의 transactional outbox처럼 어떤 시스템이든 토픽에 작업을 넣을 수 있습니다. API를 거치지 않은
작업이면 worker가 작업 레코드를 만듭니다.

```json
{
  "specVersion": "1",
  "jobId": "4f6c2a0e-0b7d-4a43-9d55-0d1c2b6b1a77",
  "request": {"documentId": "inv-2026-0042", "source": "invoices/0042.pdf", "docType": "invoice"}
}
```

키는 `documentId`입니다. 헤더에 `traceparent`(W3C)를 넣으면 worker의 span이 내 trace에 이어집니다.

배치 실행기는 `jobId` 옆에 `"runId"`(최대 200자)를 넣을 수 있습니다. worker는 이 값을 쓰지 않고 결과
이벤트에 그대로 돌려주므로, 실행기가 결과를 자기 실행과 맞춰 볼 수 있습니다. worker가 모르는 필드는 무시합니다.

## 결과 이벤트

끝난 작업마다 `qaechi.parse.results`에 `documentId`를 키로 발행합니다.

```json
{
  "specVersion": "1", "jobId": "4f6c2a0e-...", "documentId": "inv-2026-0042",
  "docType": "invoice", "status": "succeeded", "resultId": "9b1e...", "route": "parser",
  "groundedness": "yes", "error": null, "errorCode": null, "runId": null, "attempts": 1,
  "finishedAt": "2026-11-30T09:12:44+00:00"
}
```

`runId`는 작업 메시지에 있던 값이고, 없으면 `null`입니다.
`errorCode`는 `status`가 `failed`일 때 채워지며, 다음 행동을 정하는 프로그램이 읽는 값입니다. `error` 문장은
사람이 읽는 용도라 버전마다 바뀔 수 있습니다.

| `errorCode` | 뜻 | 재시도하면? |
|---|---|---|
| `source_not_found` | 소스가 없음 | 소용없음 |
| `source_too_large` | `QAECHI_SOURCE_MAX_MB`나 모델 입력 한도를 넘음 | 소용없음 |
| `unsupported_format` | 읽을 수 있는 리더나 파서가 없거나 암호화된 파일 | 소용없음 |
| `invalid_request` | 요청 자체를 실행할 수 없음(잘못된 경로, 추출할 항목 없음) | 소용없음 |
| `timeout` | `QAECHI_JOB_TIMEOUT_SECONDS`를 넘김 | 될 수 있음 |
| `rate_limited` | 모델 제공자가 호출을 계속 거절함 | 나중에 |
| `upstream_error` | 소스 저장소나 모델 제공자 오류 | 될 수 있음 |
| `max_attempts` | `QAECHI_WORKER_MAX_ATTEMPTS`번 배달되고도 끝나지 않음 | 소용없음 |
| `internal` | 그 밖의 오류 | 될 수 있음 |

마이너 버전에서 코드가 늘어날 수 있으므로, 모르는 코드는 `internal`로 다루세요.

polling 대신 이 이벤트를 구독해 문서가 끝나는 즉시 내 시스템을 갱신하세요. 값은
`GET /results/{resultId}`로 가져옵니다.

## 설정

| 변수 | 기본값 | 용도 |
|---|---|---|
| `QAECHI_QUEUE` | `inline` | `kafka`이면 `POST /jobs`가 직접 실행하지 않고 발행 |
| `QAECHI_DATABASE_URL` | | PostgreSQL, MySQL, MongoDB ([고르기](#데이터베이스-고르기)). 큐 모드에서는 API와 worker가 작업을 공유하도록 필수 |
| `QAECHI_DATABASE_POOL_SIZE` | `5` | 프로세스당 연결 수 |
| `QAECHI_KAFKA_BOOTSTRAP_SERVERS` | | 브로커. 예: `kafka:9092` |
| `QAECHI_KAFKA_TOPIC_JOBS` | `qaechi.parse.jobs` | 작업 요청 |
| `QAECHI_KAFKA_TOPIC_RESULTS` | `qaechi.parse.results` | 결과 이벤트 |
| `QAECHI_KAFKA_TOPIC_DLQ` | `qaechi.parse.jobs.dlq` | 읽을 수 없는 메시지 |
| `QAECHI_KAFKA_GROUP_ID` | `qaechi-parser-worker` | worker의 consumer group |
| `QAECHI_WORKER_PROCESSES` | `1` | `worker` 명령 하나의 consumer 프로세스 수 |
| `QAECHI_WORKER_MAX_ATTEMPTS` | `3` | 한 작업을 실패로 기록하기 전 최대 전달 횟수 |
| `QAECHI_HEALTH_PORT` | | worker의 health 포트. `GET /health`는 모든 consumer 프로세스가 실행 중이고 구독을 마쳤으면 200, 아니면 503. Kubernetes probe와 컨테이너 health check용 |
| `QAECHI_HEALTH_HOST` | `0.0.0.0` | health 포트의 주소 |
| `QAECHI_KAFKA_CONF_*` | | librdkafka 설정 전부: `QAECHI_KAFKA_CONF_SECURITY_PROTOCOL=SASL_SSL`은 `security.protocol`이 됨 |

예를 들어 AWS MSK(SASL/SCRAM)는 이렇게 설정합니다.

```bash
QAECHI_KAFKA_CONF_SECURITY_PROTOCOL=SASL_SSL
QAECHI_KAFKA_CONF_SASL_MECHANISM=SCRAM-SHA-512
QAECHI_KAFKA_CONF_SASL_USERNAME=qaechi
QAECHI_KAFKA_CONF_SASL_PASSWORD=...        # 비밀 저장소에서
```

## 관측성

작업의 로그 줄에는 `job.id`, `run.id`, `document.id`가 들어갑니다. `QAECHI_LOG_FORMAT=json`이면 한 줄에 JSON 객체
하나로 남습니다([로그](observability.md#logs) 참고).

`otel` extra를 켜면 worker가 [지표](observability.md)에 `qaechi_queue_messages_total{outcome}`(`processed`,
`duplicate`, `dlq`, `gave_up`)을 더하고, trace 하나가 `POST /jobs`에서 Kafka를 거쳐 worker의 파이프라인
단계까지 이어집니다.

worker 여러 개가 모델 계정 하나를 함께 쓴다면 `QAECHI_REDIS_URL`과 `QAECHI_LLM_RPM` / `QAECHI_LLM_TPM`을
설정해 한도를 공유하고, 같은 파일이 반복되면 `QAECHI_CACHE=on`으로 결과를 다시 쓰세요.
[캐시와 호출 한도](caching-and-rate-limits.md)를 참고하세요.

[English](../queue-mode.md)
