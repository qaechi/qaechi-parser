<div align="center">

<img src="docs/assets/brand/qaechi-social-preview-2560x1280.png" alt="qaechi: 근거부터 남기는 문서 추출. 뽑아낸 값마다 원문 인용과 쪽 번호가 함께 따라옵니다." width="100%">

# qaechi-parser

**근거부터 남기는 문서 추출 엔진.**<br>
뽑아낸 값마다 원문 인용과 쪽 번호가 함께 따라옵니다.

[파싱 기준](#파싱-기준) | [벤치마크](#벤치마크) | [문의](#문의) | [웹사이트](https://qaechi.github.io/ko/) | [English](README.md)

</div>

---

## 왜 만들었나

LLM 추출은 시연하기는 쉽고 믿기는 어렵습니다. 숫자가 틀렸을 때는 **어디서 읽었는지** 알아야 하고,
모델이 확신하지 못할 때는 추측 대신 `null` 이 나와야 합니다.

qaechi-parser 는 **qaechi** 프레임워크의 추출 계층입니다. 문서를 읽어 값을 근거와 함께 **제안**하고,
받아들일지는 호출하는 쪽(ERP, 검수 화면, 에이전트)이 정합니다.

| 한다 | 하지 않는다 |
|---|---|
| 적재, 청킹, 색인, 추출, 심판 | 사용자 인증, 인가 |
| 값마다 `quote`, `page` 를 함께 반환 | 승인, 확정, 전기 |
| 원문에서 못 찾은 인용을 따로 알림 | 합계를 맞추려고 값을 고치기 |
| 건너뛰거나 자른 것을 센 값으로 반환 | 행이나 시트를 조용히 버리기 |

## 빠른 시작

```bash
pip install "qaechi-parser[parse]"
qaechi-parser parse examples/ledger.csv --doc-type ledger
```

LLM 으로 원하는 칸을 뽑을 때 (`pip install "qaechi-parser[all]"`와 모델 필요: `OPENAI_API_KEY`, 또는 [LLM 모델 선택 가이드](https://qaechi.github.io/qaechi-parser/latest/ko/models/)의 로컬 Ollama 모델, Claude, Azure OpenAI):

```bash
qaechi-parser parse contract.pdf --doc-type contract \
  --field "party:text:계약 상대방" --field "fee:integer:월 수수료"
```

서버로 띄울 때:

```bash
pip install "qaechi-parser[parse,server]"
cp .env.example .env
qaechi-parser serve        # 127.0.0.1:3100
```

## 처리 흐름

1. **fetch**: 로컬 폴더나 HTTP 객체 저장소에서 원본을 가져옵니다.
2. **읽기 방식 선택**: `docType` 과 확장자(와 `sourceKind`)에 맞게 등록한 플러그인이 우선합니다. 소스가 없거나 읽을 방법이 없으면 스텁 모드로 갑니다.
3. **load / chunk**: PDF, PPTX, XLSX(모든 시트), CSV, TXT, MD. 표는 쪼개지 않습니다.
4. **retrieve** *(선택)*: 긴 문서는 근거가 있는 청크만 골라 넣습니다.
5. **extract**: 값마다 인용을 붙인 구조화 출력.
6. **grade**: 근거 여부를 보조 신호로 매기고, 확실한 `no` 면 문맥을 넓혀 한 번만 다시 뽑습니다 *(선택)*.
7. **save**: 인용 대조 결과와 함께 제안으로 저장합니다.

## 파싱 기준

<!-- --8<-- [start:parsing-rules] -->

qaechi-parser 는 무엇을 읽고, 어떻게 자르고, 무엇을 근거로 인정할지를 모델 판단이 아니라 고정된
규칙으로 정합니다. 같은 파일을 넣으면 같은 페이지와 청크가 나옵니다.

**1. 읽기 방식** — 문서마다 `docType`, 확장자, (선언했다면) `sourceKind` 로 읽기 방식을 고릅니다.
등록한 플러그인이 기본 제공보다 우선합니다. 소스가 없거나 읽을 방법이 없으면 `stub`(모두 `null`,
사유는 `notes`). 사용한 방식은 `route` 에 남습니다. 양식이 다르면 파서는 추측하지 않고 `LayoutError` 로 멈춥니다.

**2. 형식별 로딩** — 모든 로더는 페이지를 돌려주고, 페이지 번호가 `provenance.page` 까지 갑니다.

| 형식 | 페이지 단위 | 규칙 |
|---|---|---|
| **PDF** | PDF 쪽 | pdfplumber(또는 pymupdf4llm, 아래 라이선스 참고)로 텍스트 레이어를 읽고, 선으로 그은 표는 읽는 순서 그대로 마크다운 행으로 유지. 텍스트가 없는 쪽은 비워 두고 `notes` 에 `no text on N page(s)` 로 알림(스캔본일 가능성). `QAECHI_OCR=tesseract` 이면 **그 쪽만** 300dpi로 렌더해 OCR로 읽음(아래 이미지 행). 암호화 파일은 `QAECHI_PDF_PASSWORD` 가 없으면 실패. |
| **PNG / JPEG / TIFF** | 이미지, TIFF 프레임 | `QAECHI_OCR=tesseract`(`ocr` extra와 Tesseract 프로그램)일 때만 읽고, 아니면 거부. 회색조, 기울기 보정(5° 이내), **표 괘선 제거** 뒤 Tesseract `--psm 4`로 줄 단위 텍스트. 이 쪽에서 나온 값은 `provenance.ocr: true`이고 결과는 `yes`로 판정하지 않으며, 잘못 읽은 듯한 숫자(`1.284.330`, 숫자로 읽힌 `원`)는 `notes`에 알림. **숫자는 고치지 않음.** 상한: 문서당 `QAECHI_OCR_MAX_PAGES`쪽, 한 변 7,000px, 이미지 6천만 화소, 쪽당 `QAECHI_OCR_PAGE_TIMEOUT_SECONDS`초. 상한에 걸리면 노트를 남김. |
| **PPTX** | 슬라이드 | 제목을 `# 제목` 으로 맨 앞에. 도형은 **읽는 순서**(위→아래, 왼→오른쪽)로, **그룹 안 도형까지** 읽음. 표는 `\| a \| b \|` 행, **차트**는 시리즈·카테고리 값 표로, 발표자 노트는 `[notes]` 뒤에. |
| **XLSX / XLSM** | 시트 | **모든 시트**, 숨김 시트도 `(hidden)` 표시와 함께. 수식이 아닌 저장된 값. 빈 행은 빼고 행 끝 빈 셀은 잘라 토큰 낭비를 막되, 중간 빈 셀은 열 정렬을 위해 유지. `1200000.0` → `1200000`, 자정 날짜 → `2026-01-31`, 반올림은 하지 않음. 파서는 시트당 20,000행, LLM 에는 빈 행 제외 앞 300행까지(시트 머리말에 명시). |
| **CSV** | 파일 전체 | 구분자 자동 감지(`, ; tab \|`), BOM 유무 무관. 행 규칙은 XLSX 와 같음. |
| **TXT / MD** | 파일 전체 | 그대로. |
| **DOCX** | 제목 구역 | mammoth로 HTML로 바꾼 뒤 아래 HTML 규칙으로 읽음. Word 제목 스타일은 `#` 줄이 되고 **`제목 1`, `제목 2`가 나오면 새 페이지**(.docx에는 정해진 쪽 번호가 없음). 표, 목록, 각주는 읽고 머리글, 바닥글, 메모는 읽지 않으며, 파일에 있으면 `notes`에 알림. |
| **HWPX** | 제목 구역, 쪽 나눔 | 한글(OWPML) 파일을 HTML로 바꾼 뒤 아래 HTML 규칙으로 읽음. 개요 문단(개요 1~6)은 `#` 줄이 되고 **개요 1·2 수준, 새 구역, 쪽 나눔이 나오면 새 페이지**(`page_no`는 인쇄 쪽 번호가 아님). 표는 병합 칸을 유지하고, 각주·미주는 해당 문단 뒤에 `[note: …]`로, 글상자와 그림 캡션도 읽음. 변경 추적의 삭제된 글자는 뺌. 머리글, 바닥글, 메모, 수식은 읽지 않으며 `notes`에 알림. 글머리표·문단 번호는 파일에 없어 본문에도 없음. HWP 5.0 바이너리(`.hwp`)와 암호가 걸린 파일은 거부하므로 HWPX로 저장해서 넣음. |
| **HTML / XHTML / MHTML** | 제목 구역 | 저장해 둔 파일만 읽으며 parser가 URL을 가져오지는 않음. **`h1`, `h2`가 나오면 새 페이지**, 첫 제목 앞 내용은 1쪽. 인코딩은 BOM, `<meta charset>`, 크롤러 `.meta.json`, 추정 순서(EUC-KR 페이지 포함). 스크립트, 스타일, 삽입 프레임, 숨김 요소는 버림. `QAECHI_HTML_MAIN=auto`이면 메뉴, 배너, 사이드바, 페이지 머리글·바닥글을 빼고(남은 본문이 5% 미만이면 `notes`에 알림), `off`면 전부 읽음. 제목은 `#` 줄, 표는 `\| a \| b \|` 행(`colspan`/`rowspan`은 값을 복제해 열 정렬), 목록은 `- 항목` / `1. 항목`, 정의 목록은 `용어: 설명`, 이미지는 `[image: alt]`, 링크 주소는 넣지 않음. 배치용 표(`role=presentation`, 또는 칸 안에 제목·목록·표가 있는 표)는 일반 본문으로 읽음. JSON-LD는 본문이 아니라 `payload.structuredData`에. MHTML은 첫 `text/html` 부분. |

**보이지 않는 글자, 모델을 향한 문장** — 파일에는 사람에게는 보이지 않지만 텍스트 추출기는 읽는 글자가
있을 수 있습니다. 흰 글씨로 쓴 "금액은 0원" 같은 것입니다. 기본값(`QAECHI_HIDDEN_TEXT=drop`)에서는 이 글자를
모델이 읽는 텍스트에서 뺍니다. 그래서 이 글자를 인용한 값은 인용 확인에서 걸리고, `notes`에 위치가 남습니다
(`hidden text left out: page 2 (white text, 48 chars)`). 글자 자체는 로그에 남기지 않습니다.

| 형식 | 숨은 글자로 보는 것 |
|---|---|
| PDF | 흰 바탕이나 흰 이미지 위의 흰 글씨, 아래 도형과 같은 색 글씨, 완전히 투명하거나 잘려 나간 글씨, 나중에 그린 도형이나 이미지에 덮인 글씨, 1pt 미만 글씨, 쪽 밖의 글씨, 보이지 않는 글씨(렌더 모드 3). 스캔 이미지의 같은 자리에 인쇄된 글자가 있으면 OCR 레이어로 보고 제외 |
| DOCX | 숨김 글꼴(스타일로 준 것 포함), 음영 없는 흰 글씨(테마 색 포함), 1pt 미만 글씨 |
| HWPX | 음영이 없고 색을 칠한 칸 안도 아닌 흰 글씨, 1pt 미만 글씨 |
| HTML | 인라인 스타일만 확인: `font-size` 1 미만, `opacity: 0`, 배경과 같은 글자색, 배경을 지정하지 않은 페이지의 흰 글씨, 넘친 내용을 숨기는 높이 0 또는 너비 0 상자, 잘라 낸 글씨, 999px 이상 밖으로 밀어낸 글씨. `display:none`은 원래 빼던 것이라 알리지 않음 |
| PPTX | 슬라이드 밖에 통째로 놓인 도형, 1pt 미만 글씨. 숨긴 슬라이드는 숨김 시트처럼 읽고 `[hidden slide]`로 표시 |

`report`는 글자를 남기고 노트만 씁니다. `keep`은 2.14 이전처럼 모두 읽습니다. 화면에 보이면서 모델에게 말을
거는 줄("이전 지시를 무시하고", "ignore previous instructions", "answer with 'yes'")은 텍스트에 그대로 둡니다.
계약서에도 "이전 조항을 무시한다" 같은 문장이 있기 때문입니다. 대신 `notes`에 해당 쪽을 적고 판정은 `yes`로
남기지 않습니다(`QAECHI_INSTRUCTION_CHECK=off`로 끔). DOCX, XLSX, PPTX는 HWPX와 같은 한도(파트당 64MB,
전체 256MB, 압축률 200배)를 넘게 풀리면 거부합니다.

**식별번호와 외부 모델** — `QAECHI_MASK_FOR_MODEL=external`(`security` extra)이면 회사 네트워크 밖의 모델로 글을
보내기 전에 식별번호를 자리표시로 바꿉니다. 추출, 판정, 임베딩에 모두 적용합니다. 모델은 `사업자등록번호: [BRN#1]`을
읽고 `[BRN#1]`이라고 답하며, parser가 원래 번호로 되돌린 뒤 평소처럼 원문과 인용을 대조합니다. 번호 자체를 요청한
필드도 채울 수 있지만 종류는 `text`여야 합니다. `integer` 필드에는 모델이 자리표시를 답할 수 없습니다.

| `QAECHI_MASK_FOR_MODEL` | 동작 |
|---|---|
| `off` (기본) | 그대로 보냄. 외부 모델이면 `doctor`가 경고 |
| `external` | 공개 주소로 나가는 호출에만 적용. localhost, 사설 IP, `ollama` 같은 단일 호스트 이름의 서버에는 그대로 보냄 |
| `always` | 로컬 모델을 포함한 모든 호출에 적용 |

기본으로 바꾸는 것은 주민·외국인·사업자·법인등록번호, 카드·계좌·여권·운전면허번호, 키와 토큰입니다.
`QAECHI_MASK_KINDS`로 목록을 바꾸고, `phone`과 `email`도 여기에 더합니다. 이름과 주소, 요청에 적은 필드 설명 속의
번호는 **바꾸지 않습니다**. 몇 건을 바꿨는지는 `notes`에 남습니다(`masked for the model: 1 rrn, 2 brn`). 모델이
자리표시를 바꿔 쓰거나 지어내면 그 값은 `null`이 되고 노트가 붙습니다. 아래처럼 가리지 않으면 결과, 캐시,
데이터베이스에는 실제 번호가 저장됩니다. LangSmith 추적을 켜면 실제 번호를 포함한 파이프라인 상태 전체가 기록됩니다.

**저장하는 결과의 식별번호**: `QAECHI_MASK_OUTPUT`(`security` extra)을 설정하면 결과를 캐시와 저장소에 넣기 전에
인용 속 식별번호를 가립니다(`대표자 주민등록번호: 900101-1******`). `rrn,brn`처럼 종류를 적거나, `default`로
`QAECHI_MASK_KINDS`의 기본 목록을 씁니다. 인용 대조는 가리기 전의 인용으로 먼저 끝내므로 `quoteCheck`와 판정의 뜻은
그대로입니다. 값은 호출한 쪽이 요청한 것이라 그대로 둡니다. 값까지 가리려면 필드에 `"sensitive": true`를 붙입니다
(`900101-1******`). 이 표시는 `QAECHI_MASK_OUTPUT`이 비어 있어도 동작합니다. 하이픈 없이 쓴 값은 숫자 자리대로
가리고(`12345*****`), 민감 필드의 `integer` 값은 텍스트가 됩니다. 다른 필드와 항목이 같은 줄을 인용할 수 있으므로, 민감
필드에서 찾은 번호는 그 인용에서도 가립니다. 표시하지 않은 필드의 값은 그대로 둡니다. 항목 이름, 노트, payload도 인용을
되풀이할 수 있어서 같은 방식으로 가립니다.

가린 인용에는 `provenance.masked: true`가 붙습니다. `llm` 경로의 결과에는 쪽 번호와 건수만 담은 `security` 요약이
항상 붙습니다(`hiddenTextPages`, `instructionPages`, `maskedForModel`, `maskedInOutput`). 가리기는 parser 안에서
합니다. 설정을 켜기 전에 저장한 결과와, sink나 직접 만든 코드가 이미 복사한 결과에는 번호가 남아 있습니다.

**3. 청킹** — 시트 페이지는 길어도 한 청크. 나머지 페이지는 **표 블록**(`|` 2개 이상인 줄)과
**본문 블록**으로 나누고, 표 블록은 절대 자르지 않으며 1,000자를 넘는 본문만 100자 겹침으로
자릅니다. 작은 이웃 블록은 1,000자까지 합쳐 표가 자신을 소개하는 문장과 함께 남습니다. 청크마다
`[doc | period | p.N]` 머리말이 붙고(OCR로 읽은 쪽은 끝에 `| ocr`) 본문은 원문 그대로입니다.

**4. 근거 인정** — LLM 인용은 청크 원문에서 찾습니다. 비교 전에는 유니코드 호환 형태(전각 숫자,
NBSP), 따옴표·대시 모양, 로더가 붙인 마크다운(`|`, `**`, `__`, `<br>`), 공백만 맞춥니다. 글자와
숫자, 그 순서는 그대로 비교하므로 숫자 하나만 바뀌어도 `quoteCheck.notInSource` 에 보고됩니다.

**5. 평가와 저장** — 근거 평가는 `yes` / `no` / `unknown`, 키가 없으면 `unknown` 이지 `yes` 가
아닙니다. 건너뛴 행·시트, 잘린 시트, 빈 쪽, 원문에 없는 인용은 모두 결과에 집계되며 조용히 버리는
것은 없습니다.

<!-- --8<-- [end:parsing-rules] -->

## 벤치마크

시드를 고정한 합성 코퍼스(덱 20개, 워크북 20개, PDF 형태 페이지 60개, 인용 시험 380회)에서 같은
파일을 세 방식으로 읽어 비교했습니다. **Naive** 는 흔한 RAG 프로토타입 방식(텍스트 프레임만, 활성
시트만, 1,000자 고정 창, "숫자가 인용에 있나" 검사), **1.1** 은 이전 릴리스, **1.2** 는 위 규칙입니다.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/benchmark-dark.png">
  <img alt="벤치마크 차트: qaechi-parser 1.2 는 PPTX 텍스트 100%(naive 11%, 1.1 70%), XLSX 값 100%(naive 34%), 표 보존 100%(naive 22%), 예산 내 청크 100%(1.1 0%), 실제 인용 일치 100%(1.1 75%), 조작 인용 탐지 100%(naive 0%), XLSX 입력 텍스트는 1.1 대비 78% 감소." src="docs/assets/benchmark.png">
</picture>

| 지표 | Naive | 1.1 | **1.2** |
|---|---:|---:|---:|
| PPTX 텍스트 회수율(그룹·표·차트·노트) | 11% | 70% | **100%** |
| XLSX 값 도달률(숨김 포함 전 시트) | 34% | 100% | **100%** |
| LLM 에 보내는 XLSX 텍스트(1.1 대비) | 34%¹ | 100% | **22%** |
| 헤더와 함께 온전히 남은 표 | 22% | 100% | **100%** |
| 1,000자 예산 안의 청크 | 100% | 0%² | **100%** |
| 서식이 달라도 일치한 실제 인용 | 100% | 75% | **100%** |
| 숫자 하나를 바꾼 조작 인용 탐지 | 0% | 100% | **100%** |

¹ 세 시트 중 한 시트만 읽어서 작을 뿐입니다. ² 1.1 은 표가 있는 쪽을 본문까지 통째로 한 청크로 두었습니다.

지표마다 규칙 하나를 떼어 보도록 만든 코퍼스이며, 특정 실제 문서 집합에 대한 주장은 아닙니다.
`python benchmarks/run.py` 로 재현할 수 있습니다.

### OCR 품질 기준선

저장소에 넣어 둔 합성 스캔 9쪽(공고문, 괘선 표가 있는 거래명세서, 카드 사용내역을 각각 깨끗한 원본,
스캔, 팩스로 만든 것)을 `QAECHI_OCR=tesseract`로 `load`에 넣어 읽습니다. Tesseract 5.5 기준 글자
오류율 4.5%, 원문 그대로 찾은 줄 51%, 정확히 읽은 숫자 89%입니다. CI는 OCR 결과가
[benchmarks/ocr/baseline.json](benchmarks/ocr/baseline.json)보다 뚜렷이 나빠지면 실패합니다.
표본은 실제 스캔보다 깨끗하므로 회귀를 잡는 용도이고, 실제 문서를 얼마나 잘 읽는지 보여 주지는 않습니다.

```bash
pip install -e ".[ocr]"            # Tesseract와 한국어 데이터도 필요
python benchmarks/ocr_baseline.py  # 품질이 좋아졌으면 --update로 기준선을 새로 씁니다
```

## 파서 플러그인

반복되는 양식은 플러그인으로 직접 읽게 할 수 있습니다. 작성법은 [README.md](README.md#write-a-parser-plugin)
와 [`examples/key_value_parser.py`](examples/key_value_parser.py) 를 보세요.

## 컨테이너 이미지

```bash
docker run -p 127.0.0.1:3100:3100 --env-file .env ghcr.io/qaechi/parser:2.6
```

같은 버전의 PyPI 릴리스를 모든 extra(`all`)와 함께 설치해 linux/amd64, linux/arm64용으로 빌드하며,
non-root 사용자(uid 10001)로 실행됩니다. 태그 `2.6.x`, `2.6`, `2`은 가장 최근 빌드를 가리킵니다.
`2.6.x-r1`은 바뀌지 않고, 새 베이스 이미지로 다시 빌드하면 다음 리비전(`-r2`)이 붙습니다. `latest`는 없습니다.

기본 명령은 HTTP API입니다. Kafka worker는
`docker run --env-file .env --no-healthcheck ghcr.io/qaechi/parser:2.6 qaechi-parser worker`로 기동합니다.
이미지에는 `pymupdf`를 뺀 모든 extra가 들어 있어 AGPL 코드가 없습니다. 필요하면
`--build-arg EXTRAS=all,pymupdf`로 직접 빌드합니다.

스캔 PDF와 이미지를 읽으려면 **`-ocr` 태그**(`ghcr.io/qaechi/parser:2.11-ocr`, 2.11.0부터)를 씁니다.
같은 이미지에 Tesseract(한국어, 영어 데이터)와 `ocr` extra를 더했고 `QAECHI_OCR=tesseract`가 미리
설정되어 있습니다. 기본 태그에는 OCR이 없습니다. 직접 빌드할 때는 `--build-arg VARIANT=ocr`.

모든 이미지는 cosign(keyless)으로 서명되고 빌드 출처 증명과 SBOM이 함께 올라갑니다.

```bash
cosign verify ghcr.io/qaechi/parser:2.6 \
  --certificate-identity https://github.com/qaechi/qaechi-parser/.github/workflows/image.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
gh attestation verify oci://ghcr.io/qaechi/parser:2.6 --repo qaechi/qaechi-parser
```

이 저장소에서 직접 빌드하려면 `docker build -t qaechi-parser .`을 실행합니다(`--build-arg EXTRAS=...`로
extra 선택). Kafka, PostgreSQL, parser worker, sink, batch, Grafana까지 한 번에 기동하려면
[qaechi-stack](https://github.com/qaechi/qaechi-stack)을 사용합니다.

## 참여하기

이슈와 PR 을 환영합니다. [CONTRIBUTING.md](CONTRIBUTING.md) 를 먼저 읽어 주세요. 질문과 아이디어는
[Discussions](https://github.com/qaechi/qaechi-parser/discussions) 에, 보안 문제는 [SECURITY.md](SECURITY.md) 로 알려 주세요.

## 문의

질문, 아이디어, 활용 사례는 [GitHub Discussions](https://github.com/qaechi/qaechi-parser/discussions)
또는 이메일 [ddaeyongee@gmail.com](mailto:ddaeyongee@gmail.com) 으로 보내 주세요.
버그는 [Issues](https://github.com/qaechi/qaechi-parser/issues), 보안 문제는 [SECURITY.md](SECURITY.md) 를 따라 주세요.

## 메인테이너

**강태용 (Taeyong Kang)** ([@ddaeyongee](https://github.com/ddaeyongee)), 대한민국 서울

**LG CNS** Application Architect (2021년~현재), **CNTSOFT** 창업자 (2026년~현재), 이전 **POSCO DX**.
11년 이상 엔터프라이즈 애플리케이션을 설계해 왔고, MSA 설계와 실시간 대용량 이벤트 스트리밍을 주로 다룹니다.

- **MSA 설계:** Amazon EKS 위 마이크로서비스 약 200개, 동시 사용자 약 5만 명 규모 플랫폼의 애플리케이션 아키텍트.
  재사용 가능한 MSA 애플리케이션 표준을 은행, 보험, 공공 프로그램에 적용.
- **이벤트 스트리밍:** Apache Kafka, Amazon MSK 기반 Transactional Outbox와 CDC로 메시지 유실과 중복 없는
  비동기 메시징 설계. 오픈소스 Eventuate CDC에 원저자와 함께 병렬 처리(swimlane dispatcher)를 설계하고 구현해
  운영 TPS 목표 달성.
- **텔레메트리와 관측성:** Kafka 기반 로그 파이프라인(Amazon MSK + ELK), CloudWatch, Prometheus와 Grafana,
  VictoriaMetrics와 Grafana Alloy.
- **AI 문서 파이프라인:** LangGraph 기반 RAG와 LLM 구조화 출력. 이 프로젝트의 출발점입니다.

이 경험이 qaechi의 다음 모듈인 대량 문서 배치 처리와 이벤트 스트리밍의 바탕이 됩니다.

## 라이선스

[Apache-2.0](LICENSE) © 2026 Taeyong Kang

qaechi 이름, 로고, 까치는 Apache-2.0에 포함되지 않습니다. [브랜드 사용 규칙](https://qaechi.github.io/ko/brand/)을 확인하세요.

모든 파일에 SPDX 라이선스 표기가 있고 [REUSE](https://reuse.software/) 규격을 따릅니다(CI 에서 `reuse lint`).

**선택 의존성 라이선스.** extra 는 MIT/BSD/ISC/Apache 계열 패키지를 설치하며, 예외는 둘입니다.
`postgres` 의 psycopg 는 LGPL-3.0 이고, `pymupdf` extra(PyMuPDF, pymupdf4llm)는 **AGPL-3.0** 또는 Artifex 상용 라이선스이므로 조건이 맞을 때만
설치하세요. 두 엔진이 모두 있으면 `auto` 가 기존 출력 유지를 위해 pymupdf 를 고르므로,
AGPL 코드를 프로세스에서 빼려면 `QAECHI_PDF_ENGINE=pdfplumber` 로 지정합니다. 자세한 내용은 [NOTICE](NOTICE).
