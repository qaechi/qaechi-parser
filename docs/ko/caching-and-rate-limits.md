---
title: 캐시와 호출 한도
description: 이미 처리한 문서는 저장된 결과를 다시 쓰고, API와 모든 worker 프로세스를 합쳐 모델 호출이 제공사의 분당 요청 수와 분당 토큰 수 한도를 넘지 않도록 합니다.
---

# 캐시와 호출 한도

같은 문서가 다시 들어오거나 여러 프로세스가 모델 계정 하나를 함께 쓸 때 도움이 되는 설정 두 가지입니다.
둘 다 **기본값은 꺼짐**이고, 어느 쪽도 결과의 내용을 바꾸지 않습니다.

- **결과 캐시**: 같은 요청으로 이미 처리한 파일이면 다시 추출하지 않고 저장된 결과를 바로 돌려줍니다.
- **호출 한도**: 모델 호출이 차례를 기다리게 해서, API와 모든 worker를 합쳐 제공사의 분당 요청 수와
  분당 토큰 수 한도 아래로 유지합니다.

`QAECHI_REDIS_URL`을 설정하면 두 기능 모두 모든 프로세스와 호스트가 공유합니다. 설정하지 않으면 캐시는
데이터베이스(또는 메모리)를 쓰고, 한도는 프로세스마다 따로 적용됩니다.

```bash
pip install "qaechi-parser[redis]"
export QAECHI_REDIS_URL=redis://localhost:6379/0
export QAECHI_CACHE=on
export QAECHI_LLM_RPM=500 QAECHI_LLM_TPM=200000
```

Redis 7 이상과 호환되는 서버면 됩니다: Redis, Valkey, Amazon ElastiCache, Upstash. TLS는 `rediss://`를
씁니다.

## 결과 캐시

`QAECHI_CACHE=on`으로 켭니다. 추출하기 전에 다음 항목으로 키를 만듭니다.

- **파일 내용**(SHA-256 해시. 파일 이름과 `documentId`는 상관없으므로 같은 파일을 두 번 올려도 적중합니다)
- `docType`, 요청한 `fields`, `lines`, `period`, `sourceKind`
- 추출 설정: 모델(`QAECHI_LLM_MODEL`), 프롬프트 버전, 검색 설정, 플러그인 버전
- 모델이 도는 곳: 기본 OpenAI API가 아닐 때의 공급자와 서버 주소(사용자, 비밀번호, 쿼리는 뺌), Ollama의
  `QAECHI_LLM_THINK`, Claude의 `QAECHI_LLM_EFFORT`. 같은 모델 이름이라도 다른 서버에서는 다른 빌드일 수 있습니다.
- [판정 모델](models.md#grade-model): 추출 모델과 다를 때
- qaechi-parser 버전. 업그레이드한 뒤에는 이전 코드가 만든 결과를 쓰지 않습니다.

이 중 하나라도 바뀌면 키가 달라지므로 오래된 항목이 쓰이는 일은 없습니다.

적중해도 작업마다 결과는 따로 만들어집니다. 새 `id`, 그 작업의 `jobId`와 `documentId`(모든
`provenance.documentId`에도 반영)를 갖고, `notes`에 한 줄이 붙습니다.

```json
"notes": ["cache: reused result 9b1e... from 2026-11-30T09:12:44+00:00 (same file and request)"]
```

값, 인용, 페이지, `groundedness`는 원래 결과에 저장된 그대로입니다. `stub: true`인 결과는 캐시하지
않습니다.

### 저장 위치

| 설정 | 캐시 저장소 | 프로세스 간 공유 |
|---|---|---|
| `QAECHI_REDIS_URL` | Redis, `qaechi:cache:*` 키(TTL 포함) | 예 |
| `QAECHI_DATABASE_URL` | 작업·결과와 같은 데이터베이스: `qaechi_cache` 테이블(PostgreSQL, MySQL) 또는 TTL 인덱스가 걸린 컬렉션(MongoDB) | 예 |
| 둘 다 없음 | 프로세스별 메모리, `QAECHI_CACHE_MAX_ENTRIES`개까지 | 아니요 |

`set_store()`로 넣은 사용자 저장소에 `cache_get(key)`와 `cache_put(key, result, ttl_seconds)` 메서드가
있으면 캐시도 그 저장소를 씁니다. 캐시 저장소에 연결할 수 없으면 조회는 miss로 처리되고 작업은 평소대로
실행됩니다.

`GET /health`의 `cache` 항목에 현재 저장소가 나옵니다(`off`, `redis`, `postgres`, `mysql`, `mongodb`,
`memory`).

## 모델 호출 한도

`QAECHI_LLM_RPM`, `QAECHI_LLM_TPM` 중 하나 또는 둘 다 설정합니다. 공급자와 모델 쌍(`openai:gpt-4o-mini`)마다 1분 동안 고르게 다시 채워지는
토큰 버킷 두 개가 있고, 호출 한 번은 요청 1개와 입력 길이로 추정한 크기만큼의 토큰을 씁니다. 버킷에 자리가
없으면 생길 때까지 기다립니다.

- **공유**: `QAECHI_REDIS_URL`이 있으면 버킷이 Redis에 있고 원자적으로 갱신되므로, API와 모든 worker를
  합쳐 한도가 지켜집니다. Redis에 연결할 수 없게 되면 각 프로세스가 자기 버킷으로 돌아가고 경고를 남깁니다.
- **프로세스별**: Redis가 없으면 프로세스마다 버킷이 따로 있습니다. 제공사 한도를 프로세스 수(예:
  `QAECHI_WORKER_PROCESSES` x 레플리카 수)로 나눠 설정하세요.
- **429 백오프**: 그래도 제공사가 *429 Too Many Requests*로 답하면 지수 백오프와 지터로 다시 시도하며,
  제공사의 `Retry-After`보다 일찍 시도하지 않습니다. 버킷을 공유하는 모든 프로세스가 같은 시간만큼 멈춥니다.
- **대기 상한**: `QAECHI_LLM_MAX_WAIT_SECONDS`보다 오래 기다려야 하는 호출은 멈춰 있지 않고 분명한 오류로
  작업을 실패 처리합니다.

토큰 수는 호출 전에 추정한 값이므로 한도는 제공사가 허용하는 값보다 조금 낮게 잡으세요. `GET /health`의
`llm_rate_limit` 항목에 현재 방식이 나옵니다(`off`, `local`, `redis`).

### Ollama

Ollama는 직접 운영하는 하드웨어에서 돌고 할당량이 없으므로 RPM/TPM 버킷을 거치지 않습니다. 대신
프로세스마다 동시에 `QAECHI_OLLAMA_CONCURRENCY`개(기본 `1`)까지만 보내고, 나머지는
`QAECHI_LLM_MAX_WAIT_SECONDS`까지 기다립니다. GPU 하나에 큰 요청 두 개가 몰리면 더 빨리 끝나지 않고
메모리가 부족해집니다. 서버의 `OLLAMA_NUM_PARALLEL`을 올리고 메모리가 버티는 것을 확인한 뒤에만 올리세요.

## 설정

| 변수 | 기본값 | 용도 |
|---|---|---|
| `QAECHI_REDIS_URL` | | 캐시와 호출 한도를 공유할 Redis. 예: `redis://redis:6379/0`(`[redis]` extra) |
| `QAECHI_CACHE` | 꺼짐 | `on`이면 같은 파일과 요청의 결과를 다시 씀 |
| `QAECHI_CACHE_TTL_SECONDS` | `86400` | 캐시한 결과를 보관하는 시간 |
| `QAECHI_CACHE_MAX_ENTRIES` | `1000` | 메모리 캐시의 프로세스당 항목 수 |
| `QAECHI_LLM_RPM` | `0`(꺼짐) | 모델별 분당 요청 수 |
| `QAECHI_LLM_TPM` | `0`(꺼짐) | 모델별 분당 토큰 수 |
| `QAECHI_LLM_MAX_WAIT_SECONDS` | `300` | 작업을 실패로 처리하기 전 호출이 한도를 기다리는 최대 시간 |
| `QAECHI_LLM_RATE_LIMIT_RETRIES` | `4` | 429 응답 뒤 재시도 횟수 |
| `QAECHI_OLLAMA_CONCURRENCY` | `1` | 프로세스당 동시에 보내는 Ollama 호출 수 |

## 지표

[텔레메트리](observability.md)를 켜면 다음 지표가 나옵니다.

| 지표 | 레이블 | 알 수 있는 것 |
|---|---|---|
| `qaechi_cache_lookups_total` | `outcome` | `hit`, `miss`, `error`: 결과를 얼마나 다시 쓰는지 |
| `qaechi_llm_throttled_total` | `call`, `reason` | 기다려야 했던 모델 호출. `call`은 `chat` 또는 `embed`, `reason`은 `limit`(설정한 RPM/TPM), `429`(제공사), `concurrency`(다른 Ollama 호출이 도는 중) |
| `qaechi_llm_throttle_wait_seconds` (histogram) | `call`, `reason` | 기다린 시간 |
| `qaechi_llm_tokens_total` | `call`, `provider`, `model`, `type` | 모델 서버가 센 토큰. `type`은 `input` 또는 `output`이며 실패한 호출도 셉니다 |
| `qaechi_llm_call_duration_seconds` (histogram) | `call`, `provider`, `model` | 성공한 모델 호출 하나에 걸린 시간. 한도 대기는 빼고 잽니다 |

`reason="429"`가 꾸준히 늘면 설정한 한도가 제공사가 허용하는 값보다 높다는 뜻입니다.

[English](../caching-and-rate-limits.md)
