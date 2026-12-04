# Extract — 기출 지문 영단어 빈출 추출기

수능·모의고사·TOEIC·TOEFL 등 여러 개년 기출 파일(`.pdf`, `.txt`)에서 영단어를 일괄 추출하고, **원형 복원(Lemmatization)** → **고유명사 및 불용어 제외** → **빈출 순 정렬**까지 수행하는 파이썬 파이프라인입니다.

## 폴더 구조

```text
Extract/
├── input/               # 기출 .pdf 또는 .txt 파일을 넣는 폴더
│   └── sample_csat.txt  # 테스트용 샘플 지문
├── output/              # 추출 결과(.csv, .json, .txt) 저장 폴더
├── extractor.py         # 핵심 추출/전처리/집계 알고리즘
├── run.py               # CLI 실행 스크립트
├── requirements.txt     # 의존성 목록
└── README.md
```

## 동작 원리

1. **텍스트 추출 및 정제 (`load_text_from_file`, `clean_exam_text`)**
   - 폴더 내 모든 `.pdf` / `.txt` 파일을 재귀적으로 읽습니다.
   - 평가원 수능 PDF처럼 한 파일에 **홀수형과 짝수형이 둘 다 수록된 경우에만** 중복된 뒷부분을 자동으로 제외합니다. (홀/짝 구분이 없는 일반 PDF나 한쪽 형만 있는 파일은 전체 페이지를 그대로 유지합니다.)
   - PDF 2단 편집에서 생기는 줄바꿈 하이픈(`environ-\nment` → `environment`)을 복원하고, 축약형(`wasn't`, `don't` 등)·한글 지시문·번호·특수기호를 정리합니다.
   - 고유명사 판별을 위해 대소문자와 문장 경계(`. ? !`)는 보존합니다.
2. **원형 복원 및 고유명사 제외 (`_extract_with_spacy` / `_extract_with_basic`)**
   - **`spacy` 엔진 (권장)**: 문맥 기반 품사 태깅(POS)과 개체명 인식(NER)을 사용해 `PROPN`(고유명사) 및 인명·지명·기관명(`PERSON`, `GPE`, `ORG`, `LOC` 등)을 제외하고, 동사/명사/형용사/부사의 원형(`lemma_`)을 정확히 복원합니다.
   - **`basic` 엔진 (폴백)**: `spaCy`가 설치되지 않은 환경에서도 표준 라이브러리만으로 문장 중간 대문자 기반 고유명사 필터링 및 규칙 기반 원형 복원으로 동작합니다.
3. **빈도 집계 및 정렬 (`extract_word_frequencies`)**
   - 전체 등장 횟수(`Count`), 등장한 파일/연도 수(`DocFreq`), 대표 품사(`POS`), 지문 내 실제 변화형(`Forms`)을 함께 집계합니다.
   - `Count` 내림차순 → `DocFreq` 내림차순 → 알파벳 순으로 정렬합니다.

## 설치

```powershell
cd c:\Test\Extract
pip install -r requirements.txt
python -m spacy download en_core_web_sm
```

> `spaCy`를 설치하지 않아도 `--engine auto`(기본값)로 실행하면 자동으로 `basic` 엔진으로 동작합니다. 다만 실제 수능 기출 추출에는 `spaCy` 설치를 강력히 권장합니다.

## 실행 방법

1. `Extract\input\` 폴더에 몇 개년 기출 `.pdf` 또는 `.txt` 파일들을 넣습니다.
2. 아래 명령어를 실행합니다.

```powershell
# 기본 실행 (input/ 폴더 전체 분석 -> output/ 저장)
python run.py

# 2회 이상 등장한 단어만 추출
python run.py --min-freq 2

# 특정 폴더 지정 및 출력 파일명 변경
python run.py --input "C:\Exams\CSAT_2020_2026" --prefix csat_2020_2026 --top 50

# 불용어나 고유명사도 포함해서 보고 싶을 때
python run.py --keep-stopwords --keep-proper-nouns
```

## 출력 파일 (`Extract/output/`)

- `word_frequency.csv`: 엑셀에서 바로 열 수 있는 빈출 순위표 (`Rank, Word, Count, DocFreq, POS, Forms`)
- `word_frequency.json`: 메타데이터와 전체 단어 통계 JSON
- `word_frequency_words.txt`: 빈출 순으로 정렬된 단어 원형만 한 줄씩 저장
