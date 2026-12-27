---
title: LLM 모델 선택 가이드
description: qaechi-parser를 로컬 모델, Gemini, OpenAI, Claude, Azure OpenAI에 연결하는 방법과 비용, 그리고 문서와 도메인에 맞는 모델 고르는 법. 무료 모델부터 안내합니다.
---

# LLM 모델 선택 가이드

자유 형식 문서에 쓸 모델을 고르세요. 아래 기본 권장으로 시작하고, 값이 `null`로 나올 때만 상위 모델로
올리세요.

!!! tip "기본 권장"
    **무료로 시작하세요.** 문서가 기밀이면 Ollama로 로컬 모델을, 공개해도 되는 문서면
    Gemini API 무료 등급을 쓰세요. 유료 모델로 바꾸는 건 *내 문서*로 비교해 봤을 때
    무료 모델이 값을 놓치는 경우에만 하면 됩니다.

## 모델 설정 방법

아래 설정을 바꾼 뒤에는 `qaechi-parser doctor`를 실행합니다. 프롬프트를 보내지 않고 서버, 키, 모델을
확인해 고칠 점을 알려 주며, 실패한 항목이 있으면 종료 코드 2로 끝납니다.

```text
LLM        ok    ollama  qwen3.8:27b  256K context, thinking off
Retrieval  off
Masking    off
Source     ok    local
Cache      off
Rate       off
```

`QAECHI_LLM_PROVIDER`로 모델에 연결하는 방식을 고릅니다.

| 공급자 | 연결 대상 | 이럴 때 |
|---|---|---|
| `openai` (기본값) | **도구(function) 호출을 지원하는 OpenAI Chat Completions API 형식**의 서버: OpenAI, Gemini, vLLM, LM Studio | 클라우드 모델, Ollama가 아닌 로컬 서버 |
| `ollama` | Ollama 자체 API | Ollama로 로컬 모델을 쓸 때. 문서마다 컨텍스트 크기를 맞추므로 긴 문서가 말없이 잘리지 않습니다 |
| `anthropic` | Anthropic SDK를 통한 Claude | Claude 모델. 답이 JSON 스키마를 따르도록 API가 보장합니다 |
| `azure` | Azure OpenAI | Azure 계약으로 쓰는 OpenAI 모델. `QAECHI_LLM_MODEL`은 배포 이름입니다 |

`openai`에서는 환경 변수 3개로 서버와 모델을 정합니다.

| 변수 | 역할 | 기본값 |
|---|---|---|
| `OPENAI_API_KEY` | 모델 기반 추출을 켭니다. 사용하는 서비스의 키를 넣고, 로컬 서버는 비어 있지 않은 아무 값이나 넣습니다. | *(없음: stub 모드)* |
| `OPENAI_BASE_URL` | OpenAI 대신 다른 OpenAI 호환 서버로 요청을 보냅니다. | `https://api.openai.com/v1` |
| `QAECHI_LLM_MODEL` | 그 서버에서 사용할 모델 ID입니다. | `gpt-4o-mini` |

관련 설정: `QAECHI_LLM_TIMEOUT_SECONDS`(120), `QAECHI_LLM_MAX_RETRIES`(2),
`QAECHI_LLM_MAX_INPUT_CHARS`(200,000자. 이보다 긴 입력은 잘라 내지 않고 실패 처리합니다).
제공사의 분당 요청 수와 토큰 수 한도를 지키려면 [캐시와 호출 한도](caching-and-rate-limits.md)를 보세요.

qaechi-parser가 모델에 요구하는 것:

- **도구 호출.** `openai`와 `azure`는 추출과 등급 판정에 function calling 기반 구조화 출력을 쓰므로 모델이 도구 호출을 지원해야 합니다. `ollama`와 `anthropic`은 대신 JSON 스키마로 요청합니다. Ollama는 이 스키마를 모델에 보여 주지 않으므로, `ollama`에서는 필드 이름과 설명을 문서 뒤에도 적어 보냅니다.
- **`temperature=0`.** 같은 문서에서 같은 결과가 나오도록 고정합니다. 이 값을 거부하는 서비스가 있으면 모델 ID와 함께 이슈를 남겨 주세요. Claude에는 temperature를 보내지 않습니다. 최신 Claude 모델은 샘플링 설정을 거부합니다.
- **충분히 긴 컨텍스트.** 검색 기능을 끄면 문서 전체를 한 번의 요청으로 보냅니다.

### 검색 기능과 임베딩 { #embeddings }

대부분의 문서는 통째로 읽는 편이 더 정확합니다. `QAECHI_RETRIEVE`는 모델 컨텍스트에 다 들어가지 않는
긴 문서에만 켭니다. 청크를 임베딩해 필드와 맞는 청크만 보냅니다. 임베딩은 설정이 따로 있어서, 로컬
채팅 모델에는 로컬 임베딩을 붙일 수 있습니다.

| 변수 | 기본값 | 역할 |
|---|---|---|
| `QAECHI_EMBEDDING_PROVIDER` | `openai` | `openai`(OpenAI 호환 임베딩 API) 또는 `ollama` |
| `QAECHI_EMBEDDING_MODEL` | `text-embedding-3-small`, `ollama`면 `bge-m3` | 임베딩 모델 |
| `QAECHI_EMBEDDING_DIM` | `768`, `ollama`면 `1024` | 벡터 길이. 모델과 같아야 하며 모든 벡터를 확인합니다 |
| `QAECHI_EMBEDDING_BASE_URL` | `OPENAI_BASE_URL`, `ollama`면 `QAECHI_OLLAMA_URL` | 채팅 서버와 다를 때의 임베딩 서버 |
| `QAECHI_EMBEDDING_API_KEY` | `OPENAI_API_KEY` | 그 서버의 키 |

로컬 모델이라면 `bge-m3`(1.2GB, 1024차원)가 한국어를 포함한 여러 언어를 잘 읽고 CPU로도 돌아갑니다.

```bash
ollama pull bge-m3
export QAECHI_RETRIEVE=on
export QAECHI_EMBEDDING_PROVIDER=ollama
qaechi-parser doctor     # Retrieval  ok  ollama  bge-m3  1024 dimensions, matches QAECHI_EMBEDDING_DIM
```

- 길이가 다른 벡터가 오면 비교할 수 없는 벡터로 색인을 채우지 않고, 맞출 값을 알려 주며 실패합니다. 모델이나 차원을 바꾸면 다시 색인합니다.
- `QAECHI_LLM_PROVIDER=ollama`인데 임베딩을 기본값으로 두면, 청크가 클라우드 API로 나가지 않도록 검색 기능이 꺼진 채로 동작합니다. `QAECHI_EMBEDDING_PROVIDER=ollama`로 두거나, 보내도 괜찮다면 `=openai`로 명시합니다.
- `nomic-embed-text` 같은 영어 중심 임베딩 모델은 한국어 문서에서 품질이 크게 떨어진다는 보고가 있습니다.
- qaechi-sink도 같은 Ollama 서버로 근거 벡터를 저장할 수 있습니다: `QAECHI_SINK_EMBEDDING_URL=http://localhost:11434/v1`, `QAECHI_SINK_EMBEDDING_MODEL=bge-m3`, `QAECHI_SINK_EMBEDDING_DIM=1024`.

## 설정 예시

=== "로컬 (Ollama), 무료"

    문서가 내 컴퓨터 밖으로 나가지 않습니다. 모델을 올릴 만큼 메모리가 있는 GPU나
    Apple Silicon이 필요합니다.

    ```bash
    ollama pull qwen3.8:27b           # 18GB, 256K 컨텍스트
    export QAECHI_LLM_PROVIDER=ollama # 키가 필요 없고, 기본 모델은 qwen3.8:27b
    qaechi-parser doctor              # 첫 문서 전에 서버, 모델, 컨텍스트 확인
    qaechi-parser parse contract.pdf --doc-type contract
    ```

    | 설정 | 기본값 | 역할 |
    |---|---|---|
    | `QAECHI_LLM_MODEL` | `qwen3.8:27b` | 받아 둔 모델. 12~16GB는 `gemma4:12b`, CPU만 있으면 `gemma4:e4b` |
    | `QAECHI_OLLAMA_URL` | `http://localhost:11434` | Ollama 주소. Docker Desktop 안에서는 `http://host.docker.internal:11434` |
    | `QAECHI_OLLAMA_MAX_CTX` | 모델 최대치 | 요청할 수 있는 최대 컨텍스트(토큰). GPU 메모리가 모자라면 낮춥니다 |
    | `QAECHI_OLLAMA_KEEP_ALIVE` | `10m` | 호출 뒤 모델을 메모리에 두는 시간. 배치 실행에서는 길게 둡니다 |
    | `QAECHI_OLLAMA_CONCURRENCY` | `1` | 프로세스마다 동시에 보내는 호출 수. 나머지는 기다립니다. [Ollama 한도](caching-and-rate-limits.md#ollama) 참고 |
    | `QAECHI_LLM_THINK` | `off` | 답하기 전에 추론하는 모델에서 `on` 또는 `low`, `high` 같은 단계. 느려집니다 |

    요청마다 문서에 맞는 컨텍스트를 Ollama에 요청합니다. 그래도 컨텍스트를 끝까지 채웠다면
    문서 일부가 버려진 것이므로 컨텍스트를 두 배로 늘려 다시 보냅니다. 상한에 닿으면 일부만 읽은
    결과를 돌려주지 않고 `source_too_large`로 실패합니다. 요청한 형식에 맞지 않는 답은 한 번 더
    시도한 뒤 `upstream_error`로 실패합니다.

    vLLM, LM Studio, 그리고 Ollama의 `/v1` 주소는 기본 `openai` 공급자와 `OPENAI_BASE_URL`로
    연결합니다. `/v1`에서는 Ollama가 기본 컨텍스트를 그대로 써서 긴 문서의 앞쪽이 버려질 수
    있으므로, Ollama는 `QAECHI_LLM_PROVIDER=ollama`를 권장합니다.

=== "Gemini API 무료 등급"

    카드 등록이 필요 없습니다. [Google AI Studio](https://aistudio.google.com/)에서 키를 만드세요.

    ```bash
    export OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
    export OPENAI_API_KEY=$GEMINI_API_KEY
    export QAECHI_LLM_MODEL=gemini-3.5-flash-lite   # 또는 gemini-3.8-flash
    ```

    !!! danger "무료 등급에 보낸 내용은 Google 제품 개선에 쓰입니다"
        Google 가격표에는 무료 등급의 입력 내용이 *제품 개선에 사용됨*으로 표시되어 있고,
        유료 등급은 그렇지 않습니다. 계약서, 개인정보, NDA 대상 자료는 무료 등급으로 보내지
        마세요. 이런 문서는 결제를 켜거나 로컬에서 처리하세요.

=== "OpenAI (유료)"

    ```bash
    export OPENAI_API_KEY=sk-...
    export QAECHI_LLM_MODEL=gpt-6-luna     # 현재 가장 저렴한 모델
    ```

    `OPENAI_BASE_URL`은 설정하지 않습니다.

=== "Claude (유료)"

    ```bash
    pip install "qaechi-parser[llm]"          # Anthropic SDK 포함
    ant auth login                            # 또는 export ANTHROPIC_API_KEY=...
    export QAECHI_LLM_PROVIDER=anthropic      # 기본 모델은 claude-opus-5-5
    export QAECHI_LLM_MODEL=claude-sonnet-5-5 # 비용 균형. 대량 처리는 claude-haiku-5-5
    qaechi-parser doctor                      # LLM  ok  anthropic  claude-sonnet-5-5  effort low
    ```

    | 설정 | 기본값 | 역할 |
    |---|---|---|
    | `QAECHI_LLM_EFFORT` | `low` | 답하기 전에 Claude가 생각하는 정도: `low`, `medium`, `high`, `xhigh`, `max`. 높을수록 출력 토큰 비용이 늘어납니다 |
    | `QAECHI_LLM_MAX_TOKENS` | `16000` | 답의 최대 길이. 이 한도에서 잘린 답은 저장하지 않고 `upstream_error`로 실패합니다 |
    | `ANTHROPIC_BASE_URL` | Anthropic API | API 앞에 둔 게이트웨이 주소 |

    추출 스키마는 도구 호출이 아니라 API의 JSON 출력 형식으로 강제합니다. Claude가 요청을
    거절하면 거절 분류와 함께 `upstream_error`로 실패합니다. 이를 지원하는 모델(Opus 5와 5.5,
    Sonnet 5.5, Fable 5.1과 5.2)에서는 API가 거절된 요청을 Anthropic이 권하는 모델로 먼저 다시 보내고,
    실제로 답한 모델을 로그에 남깁니다.

    Amazon Bedrock, Google Vertex AI, Microsoft Foundry의 Claude는 아직 지원하지 않습니다.

=== "Azure OpenAI (유료)"

    ```bash
    export QAECHI_LLM_PROVIDER=azure
    export AZURE_OPENAI_ENDPOINT=https://my-resource.openai.azure.com
    export AZURE_OPENAI_API_KEY=...
    export OPENAI_API_VERSION=2025-04-01-preview
    export QAECHI_LLM_MODEL=extract-prod   # 모델 이름이 아니라 배포 이름
    qaechi-parser doctor
    ```

    `doctor`는 주소와 키를 확인합니다. Azure는 키로 배포 목록을 보여 주지 않으므로, 배포
    이름이 틀리면 첫 문서에서 `upstream_error`로 드러납니다.

## 판정은 더 강한 모델로 { #grade-model }

추출이 끝나면 매번 판정을 합니다. 두 번째 호출이 값과 인용, 원문을 읽고 원문이 그 값을
뒷받침하는지(`groundedness`) 답합니다. 판정 입력은 짧으므로, 추출은 무료 로컬 모델로 두고
판정만 더 강한 유료 모델에 맡길 수 있습니다.

```bash
export QAECHI_LLM_PROVIDER=ollama              # 추출: 로컬, 무료
export QAECHI_GRADE_PROVIDER=anthropic         # 판정: Claude
export QAECHI_GRADE_MODEL=claude-sonnet-5-5
qaechi-parser doctor                           # 두 번째 모델을 확인하는 Grade 줄이 생깁니다
```

| 변수 | 기본값 | 역할 |
|---|---|---|
| `QAECHI_GRADE_PROVIDER` | `QAECHI_LLM_PROVIDER` | 판정에 쓰는 공급자 |
| `QAECHI_GRADE_MODEL` | 공급자가 같으면 `QAECHI_LLM_MODEL`, 다르면 그 공급자의 기본 모델 | 판정에 쓰는 모델 |

- 판정 모델도 원문을 읽으므로 추출과 같은 수준의 데이터 약정이 필요합니다. 판정을 분리하면
  문서마다 원문이 그 공급자로 갑니다.
- `QAECHI_MASK_FOR_MODEL=external`이면 외부 모델로 보내기 전에 식별번호를 자리표시로 바꾸고, 답에서 원래
  번호로 되돌립니다. 추출은 로컬, 판정만 유료라면 판정 호출에만 적용합니다.
- 판정이 `no`면 원문 전체로 한 번 더 추출하므로, 판정 모델도 [캐시 키](caching-and-rate-limits.md)에
  들어갑니다. 판정 모델을 바꾸면 이전 모델이 판정한 결과를 다시 쓰지 않습니다.
- `/health`에 `grade_provider`와 `grade_model`이 나옵니다. 지표는 호출마다 공급자와 모델을 붙이므로
  판정 비용을 따로 볼 수 있습니다.

## 선택지 비교

가격은 표준 등급, 100만 토큰당 USD(입력 / 출력)이며 **2026년 11월** 각 사 가격표 기준입니다.
가격은 자주 바뀌므로 예산을 잡기 전에 [OpenAI](https://developers.openai.com/api/docs/pricing),
[Claude](https://platform.claude.com/docs/en/about-claude/pricing),
[Gemini](https://aistudio.google.com/docs/pricing) 가격표를 확인하세요.

| 구분 | 예시 모델 | 비용 | 장점 | 단점 |
|---|---|---|---|---|
| **로컬 오픈 모델** | `qwen3.8:27b`, `nemotron-3.5-lightning` (Ollama) | 무료 (내 장비 사용) | 문서가 외부로 나가지 않음, 호출 제한 없음, 토큰 요금 없음 | 쓸 만한 모델은 GPU/통합 메모리 20GB 이상 필요, CPU에서는 느림, 복잡한 레이아웃에서 최상위 모델보다 정확도 낮음 |
| **Gemini 무료 등급** | `gemini-3.5-flash-lite`, `gemini-3.8-flash` | 무료 (호출 제한 있음) | 무료치고 품질이 좋음, 긴 컨텍스트, 키만 있으면 바로 사용 | 입력 내용이 Google 제품 개선에 쓰임, 프로젝트별 호출 제한, 모델과 할당량이 예고 없이 바뀜 |
| **저가 유료** | `gpt-6-luna` ($0.10 / $0.50), `claude-haiku-5-5` ($0.10 / $0.50), `gemini-3.5-flash-lite` 유료 ($0.30 / $2.50), `gpt-4o-mini` ($0.15 / $0.60, 현재 기본값) | 수백 쪽에 몇 센트 | 대량 처리에 저렴, 내 데이터로 학습하지 않음, 호출 한도가 높음 | 빽빽한 표나 긴 계약서에서 값을 놓칠 수 있음 |
| **중간 유료** | `gpt-6.1-terra` ($1 / $5), `claude-sonnet-5-5` ($2 / $10), `gemini-3.8-flash` 유료 ($0.75 / $3.75, 2026년 12월 31일까지) | 낮음 | 표와 여러 쪽짜리 문서에서 정확도가 좋음 | 대량 처리 시 비용이 쌓임 |
| **고정확 유료** | `gpt-6.2-sol` ($2 / $10), `claude-opus-5-5` ($4 / $20), `gpt-6.2-astra` ($8 / $40), `claude-fable-5-2` ($8 / $40) | 가장 높음 | 애매한 문구, 쪽을 넘나드는 참조, 텍스트로 변환한 지저분한 스캔본에 가장 강함 | 저가 등급의 10~80배 비용, 더 느림 |

어떤 모델을 고르든 qaechi-parser의 검증은 그대로 동작합니다. 모든 인용은 원문과 글자 그대로
대조되고, 값마다 그 값의 인용과도 맞대 봅니다. 인용이 없거나 인용이 그 값을 보여 주지 못하면
값은 그대로 두고 `notes`에 메모를 남기며 `groundedness`를 `unknown`으로 낮춥니다. 그래서 약한
모델을 쓰면 틀린 숫자가 조용히 섞이는 게 아니라, **`null`, `quoteCheck.notInSource` 항목, 메모가
늘어나는 것**으로 드러납니다.

## 나에게 맞는 선택

### 문서 성격별

| 문서가 이런 경우 | 시작할 선택 | 이유 |
|---|---|---|
| **기밀** (계약서, 인사, 의료, NDA 대상) | **로컬** (Ollama) | 문서가 사내 네트워크 밖으로 나가지 않습니다. 유료 등급은 받아들일 수 있는 데이터 계약이 있을 때만 쓰세요. |
| **공개 또는 민감하지 않음** (공시 보고서, 마케팅 자료) | **Gemini 무료 등급** | 비용 없이 가장 좋은 품질을 얻습니다. |
| **양식이 고정되고 반복됨** (특정 은행 거래내역서, 특정 ERP 내보내기) | **파서 플러그인** | 매번 같은 결과. [플러그인 작성하기](https://github.com/qaechi/qaechi-parser/blob/main/README.ko.md) |
| **스캔 이미지** | **OCR을 먼저 거친 뒤** 아무 모델 | qaechi-parser는 텍스트 레이어를 읽습니다. 텍스트가 없는 쪽은 `notes`에 기록됩니다. |

### 도메인별

| 도메인 | 주요 문서 | 권장 |
|---|---|---|
| **재무/회계** | 원장, 세금계산서, 거래내역서 | 반복 양식은 파서 플러그인. 모델은 로컬 또는 `gemini-3.8-flash`로 시작하고, 합계나 품목이 `null`로 나오면 `gpt-6.1-terra`로 올리세요. |
| **법무** | 계약서, 변경 계약, NDA | 로컬 우선. 정확도가 부족하면 판정부터 유료 모델에 맡기고, 그다음 받아들일 수 있는 데이터 약정이 있는 유료 모델로 추출합니다(`claude-sonnet-5-5`, `gpt-6.1-terra`, `gpt-6.2-sol`). 무료 등급은 쓰지 마세요. |
| **의료/인사/공공** | 개인정보가 담긴 기록 | 컴플라이언스 부서가 승인한 서비스가 아니라면 로컬만. |
| **영업/마케팅** | 제안서, 소개 자료, 브로슈어 | Gemini 무료 등급. 호출 제한 없이 대량 처리가 필요하면 `gpt-6-luna`. |
| **운영/물류** | 스프레드시트, 납품서, 신청서 | 안정된 양식은 파서 플러그인, 나머지는 저가 유료. |
| **연구/RAG** | 긴 논문, 매뉴얼 | 긴 컨텍스트 모델(Gemini 또는 `qwen3.8:27b`, 256K). 검색 기능은 컨텍스트보다 긴 문서에만, 로컬 모델이면 `bge-m3`로. |

### 목적별

| 목적 | 선택 |
|---|---|
| 오늘 바로 무료로 써 보기 | 민감하지 않은 파일로 Gemini 무료 등급, 또는 키 없이 stub 모드 |
| 모든 문서를 외부에 보내지 않기 | Ollama 로컬 모델 |
| 대량 처리 최저 비용 | `gpt-6-luna`, 장비가 있다면 로컬 모델 |
| 어려운 문서에서 최고 정확도 | `claude-opus-5-5` 또는 `gpt-6.2-sol`, 가장 어려운 경우 `claude-fable-5-2` 또는 `gpt-6.2-astra` |
| 추출은 로컬, 검증은 더 강하게 | Ollama로 추출하고 [판정은 유료 모델로](#grade-model) |
| 몇 달이 지나도 같은 결과 | `QAECHI_LLM_MODEL`에 정확한 모델 ID를 고정하고, 바꾸기 전에 다시 테스트 |

## 측정 결과: CPU에서 작은 로컬 모델 { #measured }

2026-12-28에 Windows 노트북(Intel Core Ultra 5 125H, 메모리 32 GB, GPU 사용 안 함, Ollama 0.40.26)에서
합성 한국어 문서 24건으로 쟀습니다. 계약서, 견적서, 입찰 공고가 8건씩이고 PDF 18건, HWPX 6건,
정답이 있는 필드는 131개입니다. 모델마다 한 번, temperature 0으로 돌렸습니다.

| 모델 | 정답 일치 (131개 중) | 비어 있음 | 틀린 값 | 원문에서 찾은 인용 | 문서당 시간 |
|---|---:|---:|---:|---:|---:|
| `gemma4:e2b` | 129 (98%) | 0 | 3 | 132 / 132 | 44초 |
| `gemma4:e4b` | 131 (100%) | 0 | 1 | 130 / 132 | 78초 |

- CPU에서는 `gemma4:e4b`를 기본으로 권합니다. `gemma4:e2b`는 두 배쯤 빠르고, 메모가 붙은 값은 꼭
  확인합니다.
- 틀린 값에는 문서에 없는 필드를 채운 경우도 들어갑니다. 부가세가 적혀 있지 않은 견적서 하나에서 두 모델
  모두 부가세를 채웠습니다. `gemma4:e4b`는 두 금액을 빼서 만들었고 그 인용은 `quoteCheck.notInSource`에
  나옵니다. `gemma4:e2b`는 합계를 적었는데, 원문에 있는 금액이라 어떤 검사에도 표시되지 않습니다.
- 이 문서들은 짧고 필드마다 값이 하나로 분명합니다. 뒤의 조항이 앞의 조항을 바꾸는 문서 3건으로 따로 쟀을
  때 `gemma4:e4b`는 값 8개 중 6개를 맞혔습니다.
- 2.16.4까지는 Ollama 모델이 필드 설명을 보지 못했습니다. 2026-12-13에 같은 문서로 잰 정답 일치는 79%와
  94%였습니다.
- 작은 모델은 필수가 아닌 키를 잘 쓰지 않습니다. 그래서 Ollama에 보내는 출력 형식은 모든 키를
  필수로 둡니다(값은 `null`이어도 됩니다). 2.12.0처럼 `quote`가 선택이면 같은 모델이 인용을 하나도
  쓰지 않았고, 정답 일치는 34%와 46%였습니다.
- 27B 이상 모델은 이 장비에서 재지 않았습니다. 위 설정 예시의 추천은 하드웨어 기준입니다.

## 바꾸기 전에 측정하기

모델 순위는 문서에 따라 달라집니다. 더 비싼 모델에 돈을 쓰기 전에:

1. 실제 문서 20~50개를 골라 기대하는 값을 적어 둡니다.
2. 후보 모델 두 개로 돌립니다(예: 로컬 모델과 `gemini-3.8-flash`).
3. 필드별로 비교합니다: 맞은 값의 수, `null`로 나온 값의 수, `quoteCheck.notInSource`에 들어간 인용의 수.
4. 시간과 토큰 수도 비교합니다. [관측성](observability.md)을 켜면 `qaechi_llm_call_duration_seconds`와
   `qaechi_llm_tokens_total`이 공급자와 모델별로 보여 줍니다.
5. 기준을 만족하는 가장 저렴한 모델을 골라 고정합니다.

[영문 페이지](../models.md)
