"""
기출 지문(.pdf, .txt)에서 영단어를 추출하고
원형 복원(Lemmatization), 고유명사/불용어 제외, 빈출 순 정렬을 수행하는 모듈.
"""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

# 시험 지문에서 어휘 목록에 불필요한 기본 불용어(기능어) 및 시험 안내어
DEFAULT_STOPWORDS: set[str] = {
    # 관사 / 대명사 / 지시어
    "a", "an", "the", "i", "you", "he", "she", "it", "we", "they",
    "me", "him", "her", "us", "them", "my", "your", "his", "its", "our", "their",
    "mine", "yours", "hers", "ours", "theirs",
    "myself", "yourself", "himself", "herself", "itself", "ourselves", "themselves",
    "this", "that", "these", "those", "who", "whom", "whose", "which", "what",
    "someone", "somebody", "something", "anyone", "anybody", "anything",
    "everyone", "everybody", "everything", "no", "none", "nothing", "nobody",
    # be / 조동사 / 기본 동사
    "be", "am", "is", "are", "was", "were", "been", "being",
    "have", "has", "had", "do", "does", "did",
    "will", "would", "shall", "should", "can", "could", "may", "might", "must",
    # 전치사 / 접속사 / 부사(기능어)
    "in", "on", "at", "to", "for", "from", "by", "with", "about", "against",
    "between", "into", "through", "during", "before", "after", "above", "below",
    "up", "down", "out", "off", "over", "under", "of", "as", "than", "like",
    "and", "but", "or", "nor", "so", "yet", "if", "because", "while", "although",
    "though", "unless", "until", "since", "when", "where", "why", "how", "whether",
    "not", "very", "too", "also", "just", "only", "even", "still", "then", "now",
    "here", "there", "all", "any", "both", "each", "few", "more", "most", "other",
    "some", "such", "own", "same", "another", "much", "many",
    # 축약/기호 잔여물 및 흔한 호칭/약어
    "mr", "mrs", "ms", "dr", "prof", "st", "etc", "eg", "ie", "vs",
    "re", "ve", "ll", "nt", "s", "t", "d", "m",
    # 로마 숫자
    "ii", "iii", "iv", "vi", "vii", "viii", "ix", "xi", "xii",
}

# spaCy NER에서 고유명사/개체명으로 제외할 타입
EXCLUDED_ENTITY_TYPES: set[str] = {
    "PERSON",       # 인명 (Einstein, Shakespeare 등)
    "ORG",          # 기관/기업 (Harvard, NASA, Google 등)
    "GPE",          # 국가/도시/주 (Korea, London, California 등)
    "LOC",          # 지명/산/강 (Alps, Amazon 등)
    "FAC",          # 시설/건물 (Eiffel Tower 등)
    "NORP",         # 국적/민족/종교/정치집단 (Korean, European 등)
    "PRODUCT",      # 제품명
    "EVENT",        # 사건/대회명 (Olympics 등)
    "WORK_OF_ART",  # 작품명
    "LAW",          # 법률명
    "LANGUAGE",     # 언어명 (English, French 등)
}

# 내용어 품사(명사, 동사, 형용사, 부사)
CONTENT_POS_TAGS: set[str] = {"NOUN", "VERB", "ADJ", "ADV"}

# 기본(fallback) 엔진용 불규칙 변화표 및 예외 단어
BASIC_IRREGULAR_LEMMAS: dict[str, str] = {
    # 단/복수 동일 또는 -s/-ies 예외
    "species": "species", "series": "series", "news": "news", "means": "means",
    # -eed / -ed 원형 유지 예외
    "indeed": "indeed", "exceed": "exceed", "proceed": "proceed", "succeed": "succeed",
    "need": "need", "feed": "feed", "seed": "seed", "weed": "weed", "speed": "speed",
    "breed": "breed", "bleed": "bleed", "deed": "deed", "greed": "greed", "creed": "creed",
    "agreed": "agree", "freed": "free", "fled": "flee",
    # -ing 원형 유지 예외
    "offspring": "offspring", "spring": "spring", "string": "string", "thing": "thing",
    "bring": "bring", "king": "king", "ring": "ring", "sing": "sing", "wing": "wing",
    "ceiling": "ceiling", "morning": "morning", "evening": "evening", "sibling": "sibling",
    "wedding": "wedding", "lightning": "lightning", "pudding": "pudding",
    # 주요 불규칙 동사
    "went": "go", "gone": "go", "going": "go", "goes": "go",
    "took": "take", "taken": "take", "taking": "take",
    "made": "make", "making": "make",
    "came": "come", "coming": "come",
    "saw": "see", "seen": "see", "seeing": "see",
    "knew": "know", "known": "know",
    "got": "get", "gotten": "get", "getting": "get",
    "gave": "give", "given": "give", "giving": "give",
    "found": "find", "thought": "think", "told": "tell",
    "became": "become", "becoming": "become", "left": "leave", "leaving": "leave",
    "felt": "feel", "brought": "bring", "began": "begin", "begun": "begin",
    "kept": "keep", "held": "hold", "wrote": "write", "written": "write", "writing": "write",
    "stood": "stand", "heard": "hear", "meant": "mean", "met": "meet",
    "ran": "run", "running": "run", "paid": "pay", "sat": "sit", "sitting": "sit",
    "spoke": "speak", "spoken": "speak", "led": "lead", "grew": "grow", "grown": "grow",
    "lost": "lose", "losing": "lose", "fell": "fall", "fallen": "fall", "sent": "send",
    "built": "build", "understood": "understand", "drew": "draw", "drawn": "draw",
    "broke": "break", "broken": "break", "spent": "spend",
    "rose": "rise", "risen": "rise", "rising": "rise",
    "drove": "drive", "driven": "drive", "driving": "drive",
    "bought": "buy", "wore": "wear", "worn": "wear",
    "chose": "choose", "chosen": "choose", "choosing": "choose",
    "taught": "teach", "caught": "catch", "sold": "sell", "fought": "fight",
    "won": "win", "winning": "win",
    "woke": "wake", "woken": "wake", "waking": "wake",
    "laid": "lay", "lain": "lie", "lying": "lie", "dying": "die", "tying": "tie",
    "ate": "eat", "eaten": "eat", "drank": "drink", "drunk": "drink",
    "slept": "sleep", "swept": "sweep", "wept": "weep", "crept": "creep",
    "dealt": "deal", "burnt": "burn", "learnt": "learn", "dreamt": "dream",
    "shook": "shake", "shaken": "shake", "shaking": "shake",
    "struck": "strike", "stuck": "stick", "hung": "hang", "dug": "dig",
    "swam": "swim", "swum": "swim", "flew": "fly", "flown": "fly",
    "threw": "throw", "thrown": "throw", "blew": "blow", "blown": "blow",
    "forgave": "forgive", "forgiven": "forgive", "forgot": "forget", "forgotten": "forget",
    "hid": "hide", "hidden": "hide", "hiding": "hide",
    "rode": "ride", "ridden": "ride", "riding": "ride",
    "bit": "bite", "bitten": "bite", "biting": "bite",
    "tore": "tear", "torn": "tear", "swore": "swear", "sworn": "swear",
    "froze": "freeze", "frozen": "freeze", "freezing": "freeze",
    "stole": "steal", "stolen": "steal",
    # 불규칙 비교급 / 최상급
    "better": "good", "best": "good", "worse": "bad", "worst": "bad",
    "farther": "far", "farthest": "far", "further": "far", "furthest": "far",
    "older": "old", "oldest": "old", "elder": "old", "eldest": "old",
    "younger": "young", "youngest": "young", "wider": "wide", "widest": "wide",
    "larger": "large", "largest": "large", "smaller": "small", "smallest": "small",
    "higher": "high", "highest": "high", "lower": "low", "lowest": "low",
    "longer": "long", "longest": "long", "shorter": "short", "shortest": "short",
    "greater": "great", "greatest": "great", "faster": "fast", "fastest": "fast",
    "slower": "slow", "slowest": "slow", "stronger": "strong", "strongest": "strong",
    "weaker": "weak", "weakest": "weak", "easier": "easy", "easiest": "easy",
    "harder": "hard", "hardest": "hard", "deeper": "deep", "deepest": "deep",
    "closer": "close", "closest": "close", "earlier": "early", "earliest": "early",
    "later": "late", "latest": "late", "hotter": "hot", "hottest": "hot",
    "colder": "cold", "coldest": "cold", "cooler": "cool", "coolest": "cool",
    "warmer": "warm", "warmest": "warm",
    # 불규칙 복수명사
    "children": "child", "men": "man", "women": "woman", "people": "person",
    "mice": "mouse", "teeth": "tooth", "feet": "foot", "geese": "goose",
    "phenomena": "phenomenon", "criteria": "criterion", "analyses": "analysis",
    "hypotheses": "hypothesis", "theses": "thesis", "stimuli": "stimulus",
    "data": "datum", "media": "medium", "bacteria": "bacterium",
    "lives": "life", "leaves": "leaf", "knives": "knife", "wives": "wife",
    "wolves": "wolf", "shelves": "shelf", "halves": "half", "selves": "self",
    "studies": "study", "studied": "study",
    # 자음 중복 유지 예외 (add -> added/adding 등)
    "added": "add", "adding": "add", "adds": "add",
    "erred": "err", "erring": "err",
}

# 자음 중복을 풀면 안 되는 끝글자 (예: add, miss, call, stuff, buzz)
KEEP_DOUBLE_CONSONANTS: set[str] = {"l", "s", "z", "f"}


@dataclass
class ExtractionConfig:
    """단어 추출 파이프라인 설정."""

    engine: str = "auto"  # "auto", "spacy", "basic"
    spacy_model: str = "en_core_web_sm"
    min_length: int = 2
    min_freq: int = 1
    exclude_proper_nouns: bool = True
    exclude_stopwords: bool = True
    content_words_only: bool = True  # spaCy 사용 시 NOUN/VERB/ADJ/ADV만 추출
    dedupe_exam_forms: bool = True   # 수능 PDF에 홀수형+짝수형이 함께 있으면 1회분만 추출
    strip_gloss_footnotes: bool = True  # '* word: 뜻' 각주 줄 제거 및 별표 출제 여부 추적
    custom_stopwords: set[str] = field(default_factory=set)


@dataclass
class WordStat:
    """단어별 빈도 및 메타데이터."""

    word: str
    count: int
    doc_freq: int
    pos: str
    forms: list[str]
    glossed_doc_freq: int = 0
    unglossed_doc_freq: int = 0


def _dedupe_korean_exam_pages(pages: list[str]) -> tuple[list[str], int]:
    """
    평가원 수능/모의고사 PDF처럼 한 파일에 '홀수형'과 '짝수형'이
    모두 수록된 경우, '짝수형'이 적힌 페이지만 골라 제외한다.

    - 여러 개년 수능(홀+짝)과 일반 PDF(홀/짝 없음)를 한 파일로 합쳐도
      '짝수형' 페이지만 정확히 빠지고 홀수형 및 일반 페이지는 모두 유지된다.
    - 홀수형만 있거나, 짝수형만 있거나, 홀/짝 구분이 없는 일반 PDF는
      단 한 페이지도 제외하지 않고 그대로 반환한다.
    """
    if len(pages) < 2:
        return pages, 0

    has_odd = any("홀수형" in p for p in pages)
    has_even = any("짝수형" in p for p in pages)

    # 홀수형과 짝수형이 둘 다 존재할 때만 '짝수형' 페이지 제외
    if not (has_odd and has_even):
        return pages, 0

    kept = [p for p in pages if "짝수형" not in p]
    skipped = len(pages) - len(kept)
    return kept, skipped


def load_text_from_file(
    file_path: Path,
    dedupe_exam_forms: bool = True,
) -> tuple[str, dict]:
    """PDF 또는 TXT 파일에서 텍스트와 로드 메타정보를 추출한다."""
    suffix = file_path.suffix.lower()

    if suffix == ".txt":
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        return text, {"total_pages": 1, "used_pages": 1, "skipped_pages": 0}

    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ImportError(
                "PDF 파일을 읽으려면 'pypdf' 패키지가 필요합니다. "
                "`pip install pypdf`로 설치해 주세요."
            ) from exc

        reader = PdfReader(str(file_path))
        pages_text = [(page.extract_text() or "") for page in reader.pages]
        total_pages = len(pages_text)
        skipped_pages = 0

        if dedupe_exam_forms:
            pages_text, skipped_pages = _dedupe_korean_exam_pages(pages_text)

        return "\n".join(pages_text), {
            "total_pages": total_pages,
            "used_pages": len(pages_text),
            "skipped_pages": skipped_pages,
        }

    raise ValueError(f"지원하지 않는 파일 형식입니다: {file_path.name}")


def _expand_contractions(text: str) -> str:
    """영어 축약형(don't, wasn't, they're 등)과 소유격('s)을 정규화한다."""
    # 불규칙 축약형 우선 처리
    irregular_contractions = [
        (r"\bwon't\b", "will not"),
        (r"\bcan't\b", "can not"),
        (r"\bshan't\b", "shall not"),
        (r"\bain't\b", "be not"),
        (r"\blet's\b", "let us"),
    ]
    for pattern, repl in irregular_contractions:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)

    # 일반 축약형
    text = re.sub(r"\b([A-Za-z]+)n't\b", r"\1 not", text, flags=re.IGNORECASE)
    text = re.sub(r"\b([A-Za-z]+)'re\b", r"\1 are", text, flags=re.IGNORECASE)
    text = re.sub(r"\b([A-Za-z]+)'ve\b", r"\1 have", text, flags=re.IGNORECASE)
    text = re.sub(r"\b([A-Za-z]+)'ll\b", r"\1 will", text, flags=re.IGNORECASE)
    text = re.sub(r"\b([A-Za-z]+)'m\b", r"\1 am", text, flags=re.IGNORECASE)
    text = re.sub(r"\b([A-Za-z]+)'d\b", r"\1 would", text, flags=re.IGNORECASE)
    # 소유격 및 it's / that's 등의 's 제거 (원 단어만 보존)
    text = re.sub(r"\b([A-Za-z]+)'s\b", r"\1", text, flags=re.IGNORECASE)
    text = re.sub(r"\b([A-Za-z]+)s'\b", r"\1s", text, flags=re.IGNORECASE)
    return text


def clean_exam_text(text: str) -> str:
    """
    기출 PDF/TXT 텍스트를 영어 NLP 분석에 적합하게 정제한다.
    문장 경계(. ? !)와 대소문자는 고유명사 판별을 위해 유지한다.
    """
    # 0. 유니코드 정규화(합자 fi/fl, 전각 영문자 등) 및 제로폭 문자/소프트 하이픈 정리
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = text.replace("\u00ad", "-").replace("\u2010", "-").replace("\u2011", "-")

    # 1. PDF 줄바꿈 하이픈 복원 (예: "environ-\nment" -> "environment")
    text = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", text)

    # 2. URL / 이메일 제거
    text = re.sub(r"https?://\S+|www\.\S+|\S+@\S+", " ", text)

    # 3. 따옴표 및 대시 기호 정규화
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = re.sub(r"[―—–]", " ", text)

    # 4. 영어 축약형 확장 (wasn't -> was not, don't -> do not 등)
    text = _expand_contractions(text)

    # 5. 한글, 원문자(①②③④⑤), 특수기호 등은 공백으로 치환하되
    #    영어, 숫자, 기본 문장부호(.,!?;:'"-)는 유지
    text = re.sub(r"[^A-Za-z0-9\s\.\,\!\?\;\:\'\"\-]", " ", text)

    # 6. 다중 공백 정리
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _load_spacy_nlp(model_name: str):
    """spaCy 모델 로드. 실패 시 예외 발생."""
    import spacy

    return spacy.load(model_name)


def _extract_with_spacy(
    text: str,
    nlp,
    config: ExtractionConfig,
    stopwords: set[str],
) -> list[tuple[str, str, str]]:
    """
    spaCy를 사용해 (lemma, pos, surface_form) 리스트를 추출한다.
    - 문맥 기반 품사 태깅(POS) + 개체명 인식(NER)으로 고유명사를 정확히 제외
    - 문맥 기반 원형 복원(lemma_) 수행
    """
    results: list[tuple[str, str, str]] = []

    # 긴 문서는 max_length를 초과하지 않도록 공백 경계 기준으로 청크 분할
    chunk_size = 100_000
    pos = 0
    text_len = len(text)
    while pos < text_len:
        end = min(pos + chunk_size, text_len)
        if end < text_len:
            split_at = text.rfind(" ", pos, end)
            if split_at > pos:
                end = split_at
        chunk = text[pos:end]
        pos = end + 1 if end < text_len and text[end] == " " else end
        doc = nlp(chunk)

        for token in doc:
            if not token.is_alpha:
                continue

            # 고유명사 및 개체명 제외
            if config.exclude_proper_nouns:
                if token.pos_ == "PROPN":
                    continue
                if token.ent_type_ in EXCLUDED_ENTITY_TYPES:
                    continue

            # 내용어(명사/동사/형용사/부사) 필터
            if config.content_words_only and token.pos_ not in CONTENT_POS_TAGS:
                continue

            lemma = token.lemma_.lower().strip()
            surface = token.text.lower().strip()

            # spaCy가 대명사 등을 '-PRON-'으로 반환하는 구버전 방어
            if not lemma.isalpha():
                continue

            if len(lemma) < config.min_length:
                continue

            if config.exclude_stopwords and (
                lemma in stopwords or surface in stopwords
            ):
                continue

            results.append((lemma, token.pos_, token.text))

    return results


def _restore_silent_e(stem: str, corpus_vocab: set[str]) -> str:
    """
    -ed / -ing 제거 후 생략된 묵음 e를 복원한다.
    1) 코퍼스 내에 stem+e 또는 stem이 직접 등장했다면 이를 최우선으로 신뢰
    2) 그 외에는 영어 철자 패턴 기반으로 e 복원 여부 결정
    """
    with_e = stem + "e"
    if with_e in corpus_vocab and stem not in corpus_vocab:
        return with_e
    if stem in corpus_vocab and with_e not in corpus_vocab:
        return stem

    # 자음 + l (enable, handle, settle, struggle 등)
    if len(stem) >= 3 and stem.endswith("l") and stem[-2] not in "aeiouyl":
        return with_e

    # 항상 묵음 e가 필요한 어말 패턴 (believe, force, organize, acknowledge, emerge, change 등)
    if stem.endswith(("v", "c", "z", "u", "dg", "rg", "ng", "eas", "uir", "ib", "at", "iz", "is", "ur", "ad", "ak", "am", "ap", "as", "av", "id", "ik", "il", "im", "in", "ip", "ir", "iv", "od", "ok", "ol", "om", "on", "op", "or", "ot", "ov", "ud", "uk", "ul", "um", "un", "up", "us", "ut")):
        # visit/limit/edit/credit/benefit/happen/open/offer 등 -it/-en/-er/-or 패턴 오복원 방지
        if stem.endswith(("it", "en", "er", "or", "on", "in", "an", "al", "el", "il", "ul")):
            if stem.endswith(("cit", "vit", "mit", "dit", "fit", "bit", "sit", "pit", "git", "hit")):
                return stem
            if stem.endswith(("pen", "ten", "sen", "ken", "ven", "den", "len", "men", "ren")):
                return stem
            if stem.endswith(("fer", "ter", "der", "ver", "ber", "ger", "ner", "mer", "per", "ser", "wer")):
                return stem
        if stem.endswith(("v", "c", "z", "u", "dg", "rg", "eas", "uir", "ib")):
            return with_e
        if stem.endswith("ng") and len(stem) >= 4 and stem[-3] == "a":
            return with_e
        if len(stem) >= 3 and stem[-2] in "aeiou" and (len(stem) == 3 or stem[-3] not in "aeiou"):
            return with_e

    # -ar (share, compare, care, prepare 등; 단 appear/clear 등은 앞이 이중모음이라 제외)
    if stem.endswith("ar") and len(stem) >= 3 and stem[-3] not in "aeiou":
        return with_e

    # -ag (engage, encourage, manage, damage 등)
    if stem.endswith("ag") and len(stem) >= 4:
        return with_e

    # -eat (create 등)
    if stem.endswith("eat") and len(stem) >= 4 and stem not in {"beat", "heat", "seat", "treat", "cheat", "repeat", "defeat", "retreat"}:
        return with_e

    return stem


def _basic_lemmatize(word: str, corpus_vocab: set[str] | None = None) -> str:
    """spaCy 미설치 환경용 규칙 + 코퍼스 어휘 기반 원형 복원."""
    vocab = corpus_vocab or set()

    if word in BASIC_IRREGULAR_LEMMAS:
        return BASIC_IRREGULAR_LEMMAS[word]

    if len(word) <= 3:
        return word

    # 복수형 / 3인칭 단수 (-ies, -es, -s)
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "xes", "zes", "sses")) and len(word) > 4:
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is", "os")):
        return word[:-1]

    # 과거형 / 과거분사 (-ied, -ed)
    if word.endswith("ied") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("ed") and len(word) > 4 and not word.endswith("eed"):
        stem = word[:-2]
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in KEEP_DOUBLE_CONSONANTS:
            if stem not in vocab:
                return stem[:-1]
        return _restore_silent_e(stem, vocab)

    # 진행형 (-ing)
    if word.endswith("ing") and len(word) > 5:
        stem = word[:-3]
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in KEEP_DOUBLE_CONSONANTS:
            if stem not in vocab:
                return stem[:-1]
        return _restore_silent_e(stem, vocab)

    return word


def _extract_with_basic(
    text: str,
    config: ExtractionConfig,
    stopwords: set[str],
) -> list[tuple[str, str, str]]:
    """
    외부 NLP 라이브러리 없이 동작하는 폴백 추출기.
    - 문장 첫 단어가 아닌데 대문자로 시작하는 단어, 연속 대문자 고유명사구(예: Albert Einstein),
      전체 대문자 약어를 고유명사로 간주해 제외
    - 코퍼스 어휘 + 규칙 기반 원형 복원 적용
    """
    results: list[tuple[str, str, str]] = []

    # 문장 단위 분리
    sentences = re.split(r"(?<=[.!?])\s+", text)

    # 1패스: 고유명사 후보 수집 + 코퍼스 내 원형 후보 어휘 수집
    proper_noun_candidates: set[str] = set()
    corpus_vocab: set[str] = set()

    for sent in sentences:
        words = re.findall(r"\b[A-Za-z]+\b", sent)
        for idx, w in enumerate(words):
            lower = w.lower()
            corpus_vocab.add(lower)
            if config.exclude_proper_nouns:
                if (idx > 0 and w[0].isupper()) or (len(w) >= 2 and w.isupper()):
                    proper_noun_candidates.add(lower)
        # 문장 첫 단어와 두 번째 단어가 모두 대문자 시작이면 고유명사구(예: Albert Einstein)로 간주
        if config.exclude_proper_nouns and len(words) >= 2 and words[0][0].isupper() and words[1][0].isupper():
            proper_noun_candidates.add(words[0].lower())

    # 2패스: 필터링 및 원형 복원
    for sent in sentences:
        words = re.findall(r"\b[A-Za-z]+\b", sent)
        for idx, w in enumerate(words):
            lower = w.lower()

            if config.exclude_proper_nouns:
                if (idx > 0 and w[0].isupper()) or (len(w) >= 2 and w.isupper()):
                    continue
                if lower in proper_noun_candidates:
                    continue

            lemma = _basic_lemmatize(lower, corpus_vocab)
            if len(lemma) < config.min_length:
                continue

            if config.exclude_stopwords and (lemma in stopwords or lower in stopwords):
                continue

            results.append((lemma, "WORD", w))

    return results


def collect_input_files(input_path: Path) -> list[Path]:
    """입력 경로(단일 파일 또는 폴더)에서 .pdf, .txt 파일 목록을 수집한다."""
    if input_path.is_file():
        return [input_path]

    if not input_path.exists():
        raise FileNotFoundError(f"입력 경로를 찾을 수 없습니다: {input_path}")

    files = sorted(
        p for p in input_path.rglob("*")
        if p.is_file() and p.suffix.lower() in {".pdf", ".txt"}
    )
    return files


# 수능/모의고사 하단 별표 각주 패턴 (예: '* recess: 오목한 곳에 두다  ** regress: 되돌아가다')
_GLOSS_TERM_RE = re.compile(r"[\*＊]{1,3}\s*([A-Za-z][A-Za-z\-\'\s]{0,40}?)\s*:")
_GLOSS_LINE_TAIL_RE = re.compile(r"[\*＊]{1,3}\s*[A-Za-z][A-Za-z\-\'\s]{0,40}?\s*:[^\n]*")


def _extract_and_strip_glosses(raw_text: str) -> tuple[str, set[str]]:
    """
    시험지 원문에서 '* word: 뜻' 형태의 별표 각주 단어를 수집하고,
    각주 텍스트 자체는 제거해 본문+각주 중복 카운트를 방지한다.
    """
    normalized = (
        unicodedata.normalize("NFKC", raw_text)
        .replace("\u200b", "")
        .replace("\ufeff", "")
        .replace("\u00ad", "-")
        .replace("\u2010", "-")
        .replace("\u2011", "-")
    )

    gloss_words: set[str] = set()
    for m in _GLOSS_TERM_RE.finditer(normalized):
        term = m.group(1).strip()
        for w in re.findall(r"[A-Za-z]{2,}", term):
            gloss_words.add(w.lower())

    stripped = _GLOSS_LINE_TAIL_RE.sub(" ", normalized)
    return stripped, gloss_words


def _lemmatize_gloss_words(gloss_words: set[str], nlp) -> set[str]:
    """수집된 별표 각주 단어들의 원형(lemma)과 원형을 모두 집합으로 반환한다."""
    if not gloss_words:
        return set()
    lemmas = set(gloss_words)
    if nlp is not None:
        doc = nlp(" ".join(sorted(gloss_words)))
        for tok in doc:
            lemmas.add(tok.text.lower())
            lemmas.add(tok.lemma_.lower())
    else:
        for w in gloss_words:
            lemmas.add(_basic_lemmatize(w))
    return lemmas


def extract_word_frequencies(
    files: Iterable[Path],
    config: ExtractionConfig | None = None,
) -> tuple[list[WordStat], dict]:
    """
    여러 기출 파일에서 영단어를 추출해 빈출 순으로 집계한다.

    Returns:
        (정렬된 WordStat 리스트, 실행 메타데이터 dict)
    """
    config = config or ExtractionConfig()
    file_list = list(files)
    stopwords = DEFAULT_STOPWORDS | {w.lower().strip() for w in config.custom_stopwords}

    # 엔진 결정
    nlp = None
    used_engine = config.engine
    if config.engine in ("auto", "spacy"):
        try:
            nlp = _load_spacy_nlp(config.spacy_model)
            used_engine = f"spacy ({config.spacy_model})"
        except Exception as exc:
            if config.engine == "spacy":
                raise RuntimeError(
                    f"spaCy 모델({config.spacy_model})을 불러올 수 없습니다.\n"
                    f"설치 명령어:\n"
                    f"  pip install spacy\n"
                    f"  python -m spacy download {config.spacy_model}"
                ) from exc
            used_engine = "basic (fallback)"

    total_counts: Counter[str] = Counter()
    doc_freqs: Counter[str] = Counter()
    glossed_doc_freqs: Counter[str] = Counter()
    unglossed_doc_freqs: Counter[str] = Counter()
    pos_counts: dict[str, Counter[str]] = defaultdict(Counter)
    surface_forms: dict[str, set[str]] = defaultdict(set)

    processed_files: list[str] = []
    empty_files: list[str] = []
    file_details: list[dict] = []
    total_extracted_tokens = 0
    total_gloss_words_seen: set[str] = set()

    for file_path in file_list:
        raw_text, load_info = load_text_from_file(
            file_path,
            dedupe_exam_forms=config.dedupe_exam_forms,
        )

        file_gloss_lemmas: set[str] = set()
        if config.strip_gloss_footnotes:
            raw_text, raw_gloss_words = _extract_and_strip_glosses(raw_text)
            file_gloss_lemmas = _lemmatize_gloss_words(raw_gloss_words, nlp)
            total_gloss_words_seen |= file_gloss_lemmas

        cleaned = clean_exam_text(raw_text)

        if nlp is not None:
            tokens = _extract_with_spacy(cleaned, nlp, config, stopwords)
        else:
            tokens = _extract_with_basic(cleaned, config, stopwords)

        if not tokens:
            empty_files.append(file_path.name)

        seen_in_doc: set[str] = set()
        seen_forms_in_doc: dict[str, set[str]] = defaultdict(set)
        for lemma, pos, surface in tokens:
            total_counts[lemma] += 1
            pos_counts[lemma][pos] += 1
            s_low = surface.lower()
            surface_forms[lemma].add(s_low)
            seen_in_doc.add(lemma)
            seen_forms_in_doc[lemma].add(s_low)

        for lemma in seen_in_doc:
            doc_freqs[lemma] += 1
            is_glossed_here = (
                lemma in file_gloss_lemmas
                or any(fm in file_gloss_lemmas for fm in seen_forms_in_doc[lemma])
            )
            if is_glossed_here:
                glossed_doc_freqs[lemma] += 1
            else:
                unglossed_doc_freqs[lemma] += 1

        total_extracted_tokens += len(tokens)
        processed_files.append(file_path.name)
        file_details.append(
            {
                "file": file_path.name,
                "tokens": len(tokens),
                "gloss_terms": len(file_gloss_lemmas),
                **load_info,
            }
        )

    # 빈도 내림차순 -> 등장 파일 수 내림차순 -> 알파벳 오름차순 정렬
    stats: list[WordStat] = []
    for word, count in total_counts.items():
        if count < config.min_freq:
            continue
        dominant_pos = pos_counts[word].most_common(1)[0][0]
        forms = sorted(surface_forms[word])
        stats.append(
            WordStat(
                word=word,
                count=count,
                doc_freq=doc_freqs[word],
                pos=dominant_pos,
                forms=forms,
                glossed_doc_freq=glossed_doc_freqs[word],
                unglossed_doc_freq=unglossed_doc_freqs[word],
            )
        )

    stats.sort(key=lambda s: (-s.count, -s.doc_freq, s.word))

    meta = {
        "engine": used_engine,
        "files_processed": len(processed_files),
        "file_names": processed_files,
        "empty_files": empty_files,
        "file_details": file_details,
        "total_tokens": total_extracted_tokens,
        "unique_words": len(stats),
        "unique_gloss_lemmas": len(total_gloss_words_seen),
    }
    return stats, meta


def save_results(
    stats: list[WordStat],
    meta: dict,
    output_dir: Path,
    prefix: str = "word_frequency",
) -> dict[str, Path]:
    """추출 결과를 CSV, JSON, TXT 형식으로 저장한다."""
    output_dir.mkdir(parents=True, exist_ok=True)

    csv_path = output_dir / f"{prefix}.csv"
    json_path = output_dir / f"{prefix}.json"
    txt_path = output_dir / f"{prefix}_words.txt"

    # 1. CSV (엑셀에서 한글/영문 깨짐 방지를 위해 utf-8-sig 사용)
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Rank",
            "Word",
            "Count",
            "DocFreq",
            "UnglossedDocs",
            "GlossedDocs",
            "POS",
            "Forms",
        ])
        for rank, item in enumerate(stats, start=1):
            writer.writerow([
                rank,
                item.word,
                item.count,
                item.doc_freq,
                item.unglossed_doc_freq,
                item.glossed_doc_freq,
                item.pos,
                ", ".join(item.forms),
            ])

    # 2. JSON
    payload = {
        "meta": meta,
        "words": [
            {
                "rank": rank,
                "word": item.word,
                "count": item.count,
                "doc_freq": item.doc_freq,
                "unglossed_doc_freq": item.unglossed_doc_freq,
                "glossed_doc_freq": item.glossed_doc_freq,
                "pos": item.pos,
                "forms": item.forms,
            }
            for rank, item in enumerate(stats, start=1)
        ],
    }
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 3. TXT (빈출 순 단어만 한 줄에 하나씩)
    txt_path.write_text(
        "\n".join(item.word for item in stats),
        encoding="utf-8",
    )

    return {"csv": csv_path, "json": json_path, "txt": txt_path}
