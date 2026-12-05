# 영단어 기출 추출·난이도 분류·단어장 자동화 파이프라인 가이드 (범용)

> **목적:** 이 문서는 기출 시험지 PDF로부터 **빈출 영단어 추출 → 공식 난이도(CEFR) 산술평균 분류 → 노이즈/미분류 정제 → 단계별 세분화 → LLM 뜻/예문 자동 생성 → 앱용 JS 덱 빌드**까지의 전 과정을 정리한 범용 설계·운영 설명서입니다.  
> 추후 수능 외 **토익(TOEIC), 토플(TOEFL), 텝스(TEPS), 공무원, 편입 영어** 등 새로운 시험 단어장을 만들 때, **LLM(에이전트)에게 이 문서를 먼저 읽히고 시험 특성에 맞게 옵션을 조정**해 실행할 수 있도록 작성되었습니다.

---

## 1. 전체 파이프라인 구조 (5단계)

```text
[1단계] 기출 PDF 수집 (시험 회차별 개별 파일 유지, 병합 금지)
   ↓  Extract/input/<exam_name>/
[2단계] 텍스트 추출 · 정제 · 빈도 집계 (Extract/run.py, extractor.py)
   ↓  Extract/output/word_frequency.json (.csv, _words.txt)
[3단계] 공식 난이도 사전 통합 · 산술평균 · 미분류 정제 (Extract/classify_cefr.py)
   ↓  Extract/output/cefr/all_classified.json (.csv, by_level/)
[4단계] 단계별 세분화 · 기존 데이터 재사용 · IPA 발음기호 자동 채우기 (Extract/prepare_stages.py)
   ↓  Extract/output/stages/master_vocab.json, todo_enrich.json
[5단계] LLM 배치 뜻/예문/해석 생성 · 4중 검증 · 앱용 JS 덱 빌드 (Extract/enrich_vocab_gemini.py)
   ↓  data/<exam>_lv*.js
```

---

## 2. 1~2단계: 기출 수집 및 텍스트 추출 (`extractor.py`, `run.py`)

### 2.1 입력 파일 구성 원칙
- **절대 수백 페이지짜리 1개 PDF로 합치지 말 것.**
  - 시험 회차별(연도·월별)로 파일이 분리되어 있어야 **`DocFreq`(몇 개의 서로 다른 시험에 출제되었는지)**가 정확히 계산됩니다.
  - 1회성 지문 소재어(예: 특정 지문에만 12번 등장한 `buffalo`, `snowman`)를 걸러내는 가장 강력한 기준이 `Count`가 아니라 **`DocFreq ≥ 2`**입니다.
- **문제지 PDF만 투입:** 해설지·정답표·듣기 대본이 섞이면 통계가 오염됩니다. (듣기 어휘까지 의도적으로 포함할 때만 대본 투입)

### 2.2 공통 필수 전처리 및 버그 방지 규칙
실제 대량 PDF 처리 과정에서 확인된 필수 안전장치입니다:
1. **스캔본(이미지) PDF 자동 감지:** 텍스트 추출 토큰이 `0`인 파일은 `meta["empty_files"]`에 기록하고 경고 출력 후 제외(또는 OCR 처리).
2. **유니코드 정규화 (`NFKC`) + 하이픈 처리:**
   - `unicodedata.normalize("NFKC", text)`로 합자(`ﬁ`, `ﬂ`, `ﬀ`) 및 전각 영문자(`Ａ`→`A`)를 ASCII로 변환.
   - 한국 HWP 기반 PDF에 다수 포함되는 **소프트 하이픈(`\u00ad`)**은 삭제하지 말고 ASCII `-`로 변환한 뒤 줄바꿈 하이픈(`environ-\nment`→`environment`)을 병합해야 `self-centered` 같은 복합어가 깨지지 않음.
3. **대소문자 무관 축약형 확장:** `_expand_contractions`에 반드시 `re.IGNORECASE` 적용 (`DON'T`, `IT'S` 등).
4. **`spaCy` `token.is_stop` 사용 금지:**
   - `spaCy` 기본 불용어 리스트는 `make`/`made`는 제외하고 `makes`/`making`은 남기는 등 **변화형 반쪽 누락 버그**를 일으키며, `however`, `therefore`, `various`, `amount` 같은 핵심 어휘도 빼버림.
   - 반드시 자체 관리하는 `DEFAULT_STOPWORDS` + 품사 필터(`NOUN`, `VERB`, `ADJ`, `ADV`)만 사용.
5. **고유명사 제외:** `spaCy` `PROPN` 및 NER(`PERSON`, `ORG`, `GPE`, `LOC`, `FAC`, `NORP`, `EVENT`, `WORK_OF_ART`, `LANGUAGE` 등) 제외.

### 2.3 시험 유형별 예외 처리 가이드 (범용 적용 기준)

| 시험 유형 | 홀/짝수형 중복 제거 | 별표 각주(`* word: 뜻`) | 도메인 특화 노이즈 / 예외 처리 | 추천 보조 사전 |
|---|---|---|---|---|
| **수능 / 모평 / 학평** | **ON** (`dedupe_exam_forms=True`)<br>한 파일에 `홀수형`+`짝수형` 공존 시 짝수형 페이지만 제외 | **ON (스마트 필터)**<br>각주 줄 제거 + `GlossedDocs > 0 && UnglossedDocs == 0`인 미분류만 제외 *(다른 시험에 무별표 출제 시 생존)* | 원문자(`①~⑤`), 한글 지시문, 빈칸 밑줄 제거 | `NAWL` (대학 학술 963어군) |
| **토익 (TOEIC)** | **OFF** (해당 없음) | **OFF** (각주 없음) | 이메일/공지 헤더(`From:`, `To:`, `Subject:`, `RE:`, `Attn:`), 회사명/인명/직함, 날짜·통화·시간 약어(`a.m.`, `p.m.`, `USD`, `ext.`) 필터 강화 | `TSL` (TOEIC Service List, 1,200) + `BSL` (Business Service List, 1,700) |
| **토플 (TOEFL) / IELTS** | **OFF** | **OFF** | 전공별 1회성 전문용어(지질/생물/고고학)는 `DocFreq ≥ 2` 컷오프로 자연 제거 | `NAWL` + `AWL` (Academic Word List) |
| **공무원 / 편입 / TEPS** | **OFF** *(단, 가/나형 합본 PDF면 동일 원리로 변형)* | **OFF** | C1~C2 이상 고난도 어휘 비중이 매우 높으므로 기초 컷오프를 높게 설정(`≤ 2.5` 또는 `≤ 3.0` 제외) | `Octanove C1~C2` + `GRE/SAT` 어휘 리스트 |

---

## 3. 3단계: 공식 난이도 분류 및 미분류 정제 (`classify_cefr.py`)

### 3.1 난이도 수치화 및 산술평균 공식
- 국제 표준 CEFR 등급을 1~6점으로 선형 매핑:
  - `A1 = 1`, `A2 = 2`, `B1 = 3`, `B2 = 4`, `C1 = 5`, `C2 = 6`
- **기본 통합 사전 (`Extract/cefr_data/`):**
  1. `cefrj-vocabulary-profile-1.5.csv` (CEFR-J, A1~B2, CC BY-SA 4.0)
  2. `octanove-vocabulary-profile-c1c2-1.0.csv` (Octanove, C1~C2, CC BY-SA 4.0)
  3. `oxford-5k.csv` (Oxford 5000, A1~C1)
  4. 도메인 보조 사전 (수능: `NAWL.json` → CEFR 미매칭 학술 어휘에 `4.5점 (B2/C1)` 부여)
- **산술평균 규칙:**
  - 한 단어가 여러 출처나 여러 품사에서 복수의 CEFR 등급에 해당하면 **고유 등급 집합의 산술평균**을 사용합니다.
  - 예: `{A2(2), B1(3)}` → **`2.5`**, `{A1(1), A2(2), B2(4)}` → **`2.33`**
  - 영미 철자 병기(`analyze/analyse`, `color/colour`)는 `/` 기준으로 분리해 양쪽 모두 인덱싱합니다.

### 3.2 미분류 단어 4단계 정제 프로세스
1차 직접 매칭 후 남는 미분류 단어는 바로 버리지 말고 반드시 아래 4단계를 거칩니다:
1. **2차 자동 복구:**
   - 지문 실제 형태(`forms`) 재매칭 (`specie`→`species`, `datum`→`data`, `clothe`→`clothes`)
   - `-ing` 동명사 어간 복구 (`thinking`→`think`, `processing`→`process`) 및 `-ly` 부사 어간 복구
   - 알려진 `spaCy` 오복원 보정 (`sens`→`sense`)
2. **접두사 조각 및 비단어 노이즈 제거 (`UNLISTED_NOISE`):**
   - 하이픈 분리로 단독 출현한 접두사(`non`, `co`, `pre`, `anti`, `sub`, `multi` 등), 단위/약어(`km`, `ml`, `gps`, `min`), 구문 잔여물(`accord`←`according to`, `quo`←`status quo`, `versa`←`vice versa`)을 `excluded_noise.csv`로 분리.
3. **시험별 특화 필터 + 빈도/출제수 컷오프:**
   - *(수능의 경우)* 스마트 별표 필터 적용 → 매번 별표로만 나온 단어는 `excluded_gloss_only.csv`로 제외.
   - `DocFreq == 1` (단 1개 시험에만 등장한 1회성 소재어)은 `unlisted_single_doc.csv`로 아카이브.
4. **남은 핵심 미분류 (`DocFreq ≥ 2`) LLM 일괄 태깅 (`llm_tagged_cefr.json`):**
   - 1~3단계를 통과한 `DocFreq ≥ 2` 단어는 보통 수백 개(수능 기준 625개)로 압축되며, **대부분 시험 핵심 어휘**입니다.
   - LLM으로 각 단어에 대해 3가지 중 하나를 태깅해 JSON으로 저장:
     - 숫자(`1`~`6`, `0.5` 단위 허용): CEFR 난이도 부여
     - `"MERGE:<원형>"`: `spaCy` 오복원 단어를 기존 CEFR 원형에 병합 (`taxis`→`MERGE:tax`, `contexts`→`MERGE:context`)
     - `"SKIP"`: 남은 고유명사/약어/조각 제외

---

## 4. 4단계: 대중 공개용 레벨(단계) 세분화 설계 원칙 (`prepare_stages.py`)

### 4.1 기초 단어 컷오프 기준
- **초등/입문 기초 제외:** `'A1' not in cefr_levels`
  - 단순히 `LevelScore <= 2.0`만 자르면 `make`(`A1` 동사 + `B2` 명사 = `2.5`)나 `man`(`A1`+`C1` = `3.0`)처럼 초등 기초 뜻이 메인인 단어가 살아남습니다.
  - **`A1`이 하나라도 포함된 단어를 제외**하면 초등 기초 어휘가 깔끔하게 걸러집니다.
  - *(더 쉬운 입문용 덱을 만들고 싶을 때만 `A1` 제외를 해제)*
- **출제 신뢰도 컷오프:** `DocFreq ≥ 2` (최소 2개 이상의 서로 다른 시험 회차에 출제)

### 4.2 경계값 공유(Overlap / Bridge) 단계 설계
- 단계를 굳이 수학적 서로소(disjoint)로 칼같이 나눌 필요가 없습니다.
- 산술평균 경계값(**`2.5`, `3.5`, `4.5`**)은 실제로 **두 CEFR 등급에 동시에 걸쳐 있는 연결(Bridge) 어휘**이므로, **폐구간으로 양쪽 인접 단계에 모두 포함**시키는 것을 권장합니다.
  - 인접 단계 간 약 **20~30% 자연스러운 복습·연결 구간** 형성
  - 사용자가 특정 단계 하나만 골라 학습해도 경계 핵심 어휘가 누락되지 않음

#### [예시] 수능 4단계 기준 (6개년 42개 시험지, 고유 4,157단어)
| 단계 | 타겟 등급 | `LevelScore` (폐구간) | 특징 |
|---|---|---|---|
| **Lv.1** | 4~5등급 · 기초 필수 | `2.0 ~ 2.5` | `A2` ~ `A2/B1` (2.5점 브릿지 공유) |
| **Lv.2** | 3등급 · 수능 기본 | `2.5 ~ 3.5` | `A2/B1` ~ `B1/B2` |
| **Lv.3** | 2등급 · 수능 핵심 | `3.5 ~ 4.5` | `B1/B2` ~ `B2/C1` + `NAWL` |
| **Lv.4** | 1등급 · 킬러·고난도 | `4.5 ~ 6.0` | `B2/C1` ~ `C2` (1등급 변별 어휘) |

> **다른 시험 적용 시 레벨 조정 팁:**
> - **토익(TOEIC):** 600점대(`2.0~3.0`) / 750점대(`3.0~4.0`) / 850~900+(`4.0~5.5`) 3단계 추천
> - **토플/편입:** `2.5` 이하 기초를 더 과감히 제외하고 `B2(3.5~4.5)` / `C1(4.5~5.5)` / `C2(5.5~6.0)` 중심 3단계 추천
> - **볼륨 조절:** 특정 단계 단어 수가 너무 많으면 `Count ≥ 3` 또는 `DocFreq ≥ 3`으로 빈도 컷만 올려서 1,000~2,000단어 규모로 맞출 수 있음.

---

## 5. 5단계: 기존 데이터 재사용 · 발음기호 · LLM 배치 생성 (`enrich_vocab_gemini.py`)

### 5.1 비용·할루시네이션 최소화 원칙
1. **기존 `data/*.js` 우선 재사용:** 앱에 이미 검증된 `phonetic / pos / meaning / example / exampleKo`가 있는 단어는 Node.js로 파싱해 100% 그대로 재사용 (LLM 호출 0원).
2. **발음기호(`phonetic`)는 사전 우선:** `eng_to_ipa` (CMUdict)로 먼저 자동 채우고(약 98% 커버), 미등록 신조어/파생어(약 2%)만 LLM에 생성 요청.
3. **LLM 배치 호출 표준 스펙:**
   - **배치 크기:** 30~40단어 / 1회 호출 (출력 잘림·할루시네이션 방지 최적 구간)
   - **병렬 워커:** 3~4 workers + HTTP `429/5xx` 지수 백오프 재시도
   - **출력 형식 강제:** `response_format: {"type": "json_object"}` (또는 Structured Outputs Schema)
   - **체크포인트 저장:** 배치 완료 즉시 `enriched_cache.jsonl`에 append → 중단 시 재실행하면 완료 단어 자동 스킵
   - **권장 모델:** `gemini-4-hydrogen` (`reasoning_effort: "medium"`) — 속도·품질·무료 티어/비용 균형 최적 *(Google OpenAI 호환 엔드포인트 `https://generativelanguage.googleapis.com/v1beta/openai/chat/completions` + `Bearer` 인증 사용)*
4. **4중 자동 검증 (통과 못한 단어만 자동 재시도 라운드 투입):**
   - 요청 단어와 응답 단어 1:1 철자 일치
   - `meaning`에 한글(`[가-힣]`) 정상 포함
   - `example` 영문장 내에 타겟 단어(또는 변화형/어간) 실제 포함
   - `exampleKo`에 한글(`[가-힣]`) 정상 포함

---

## 6. 앱 연동 체크리스트 (Lexicon / Voca 웹앱 기준)

새 단어장 JS 파일(`data/<exam>_lv*.js`)을 앱에 붙일 때 확인할 사항:
1. **파일 형식:** `window.VOCAB_DECKS.push({ key, title, words: [{ id, word, phonetic, pos, meaning, example, exampleKo }] })`
2. **짧은 `title` 사용:** 모바일 상단 상태바 잘림 방지를 위해 `title`은 6~8자 이내(예: `수능 Lv.1`, `토익 700`)로 유지하고, 상세 등급 설명은 `app.js`의 서브탭 라벨 매핑(`*_SHORT_LABELS`)에 분리.
3. **캐시 무효화:** `index.html`의 `?v=` 쿼리 버전과 `sw.js`의 `CACHE_NAME`을 함께 +1 갱신.
4. **문법 검증:** 푸시 전 반드시 `node --check app.js && node --check sw.js && for f in data/*.js; do node --check "$f"; done` 실행.
5. **Git 용량 관리:** 원본 기출 PDF 폴더(`Extract/input/<exam>/`)와 중간 캐시(`enriched_cache.jsonl`)는 `.gitignore`에 등록해 레포 비대화 및 저작권 이슈 방지.

---

## 7. 추후 LLM에게 작업 지시할 때 사용할 프롬프트 템플릿

> 아래 문장을 복사해 `[ ]` 부분만 바꿔 LLM에게 전달하면 이 파이프라인 그대로 새 시험 단어장을 구축할 수 있습니다.

```text
Extract/PIPELINE_GUIDE.md를 먼저 읽고, 이 설계 원칙대로 [시험명: 예) 토익 / 토플 / 편입] 단어장을 구축해줘.
- 입력 PDF 위치: Extract/input/[폴더명]/
- 예외 처리: [예: 홀짝 제거 OFF, 별표 각주 OFF, 이메일 헤더/약어 노이즈 제거]
- 보조 사전: [예: TSL + BSL / NAWL / GRE]
- 단계 구성: [예: 3단계 (600점대 2.0~3.0 / 750점대 3.0~4.0 / 900점대 4.0~5.5), 경계값 공유]
- 기초 단어 컷오프: [예: A1 포함 제외, DocFreq >= 2]
- 기존 data/*.js 재사용 + eng_to_ipa 발음기호 적용 후, 신규 단어만 배치 생성 및 4중 검증해줘.
```
