"""
기출 빈출 어휘(word_frequency.json)를 공식 난이도 리스트
(CEFR-J A1~B2 + Octanove C1~C2 + Oxford 5000 A1~C1 + NAWL 학술 어휘)와
교집합·2차 매칭해 난이도별로 분류하는 스크립트.

처리 단계 (1~3단계):
  1단계: 공식 CEFR 사전 통합(CEFR-J + Octanove + Oxford 5000) + 2차 자동 매칭
         (forms 원형 매칭, -ing 동명사 어간 복구, NAWL 학술 어휘 보조 매칭)
         - A1=1, A2=2, B1=3, B2=4, C1=5, C2=6
         - 다중 난이도 해당 시 고유 난이도 값들의 산술평균 적용 (예: A2+B1 -> 2.5)
  2단계: 하이픈 분리 접두사 조각(non, co, pre 등) 및 비단어 노이즈 분리 제거
  3단계: 남은 미분류 단어에 빈도 컷오프(--min-unlisted-freq 2) 적용
         -> Count >= 2는 LLM 태깅 후보(unlisted_candidates.csv),
            Count == 1은 희귀어(unlisted_rare_1x.csv)로 분리 보관

사용 예시:
    python Extract/classify_cefr.py
    python Extract/classify_cefr.py --min-unlisted-freq 3
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CEFR_DIR = BASE_DIR / "cefr_data"

CEFR_TO_NUM: dict[str, int] = {
    "A1": 1,
    "A2": 2,
    "B1": 3,
    "B2": 4,
    "C1": 5,
    "C2": 6,
}
NUM_TO_CEFR: dict[int, str] = {v: k for k, v in CEFR_TO_NUM.items()}

CEFRJ_CSV = CEFR_DIR / "cefrj-vocabulary-profile-1.5.csv"
OCTANOVE_CSV = CEFR_DIR / "octanove-vocabulary-profile-c1c2-1.0.csv"
OXFORD5K_CSV = CEFR_DIR / "oxford-5k.csv"
NAWL_JSON = CEFR_DIR / "NAWL.json"
LLM_TAGGED_JSON = CEFR_DIR / "llm_tagged_cefr.json"

# 2단계: 미분류 상태에서 제거할 접두사 조각 및 비단어 노이즈
UNLISTED_NOISE: set[str] = {
    # 하이픈 분리로 단독 출현한 접두사/결합형 조각
    "non", "co", "pre", "anti", "sub", "inter", "intra", "multi", "semi",
    "bio", "geo", "eco", "neuro", "pseudo", "micro", "macro", "meta",
    "hyper", "ultra", "mid", "post", "ex", "re", "un", "dis", "mis",
    "tele", "cyber", "thermo", "socio", "psycho", "techno", "ethno",
    "hydro", "electro", "quasi", "counter", "trans", "bi", "tri", "mono",
    # 단위·약어·PDF 잔여물
    "km", "cm", "mm", "ml", "kg", "mg", "mb", "gb", "cd", "qr", "tv",
    "da", "ao", "ar", "de", "fi", "la", "mi", "sd", "vo", "wi", "al",
    "el", "et", "le", "en", "di", "th", "nd", "rd", "st", "pm", "am",
}

# spaCy 원형 복원 오작동 보정 (예: senses -> sens)
SPACY_LEMMA_FIXES: dict[str, str] = {
    "sens": "sense",
    "specie": "species",
    "datum": "data",
    "clothe": "clothes",
    "medium": "medium",
}


def load_cefr_map() -> dict[str, set[int]]:
    """CEFR-J + Octanove + Oxford 5000을 통합해 단어 -> 고유 난이도 집합 매핑 생성."""
    word_levels: dict[str, set[int]] = defaultdict(set)

    # 1) CEFR-J & Octanove (컬럼: headword, CEFR)
    for path in (CEFRJ_CSV, OCTANOVE_CSV):
        if not path.exists():
            raise FileNotFoundError(f"CEFR 데이터 파일이 없습니다: {path}")
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                raw_hw = (row.get("headword") or "").strip()
                cefr = (row.get("CEFR") or "").strip().upper()
                if not raw_hw or cefr not in CEFR_TO_NUM:
                    continue
                lv = CEFR_TO_NUM[cefr]
                for variant in raw_hw.split("/"):
                    w = variant.strip().lower()
                    if re.fullmatch(r"[a-z]+", w):
                        word_levels[w].add(lv)

    # 2) Oxford 5000 (컬럼: word, level)
    if OXFORD5K_CSV.exists():
        with OXFORD5K_CSV.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                w = (row.get("word") or "").strip().lower()
                cefr = (row.get("level") or "").strip().upper()
                if re.fullmatch(r"[a-z]+", w) and cefr in CEFR_TO_NUM:
                    word_levels[w].add(CEFR_TO_NUM[cefr])

    return word_levels


def load_nawl_set() -> set[str]:
    """NAWL (대학 학술 어휘 963개 및 변화형) 집합을 로드한다."""
    if not NAWL_JSON.exists():
        return set()
    data = json.loads(NAWL_JSON.read_text(encoding="utf-8"))
    words: set[str] = set()
    if isinstance(data, dict):
        for head, forms in data.items():
            h = head.strip().lower()
            if re.fullmatch(r"[a-z]+", h):
                words.add(h)
            if isinstance(forms, list):
                for fm in forms:
                    fw = str(fm).strip().lower()
                    if re.fullmatch(r"[a-z]+", fw):
                        words.add(fw)
    return words


def resolve_secondary_cefr(
    word: str,
    forms: list[str],
    cefr_map: dict[str, set[int]],
) -> tuple[set[int], str] | None:
    """
    1차 직접 매칭 실패 시 2차 자동 매칭을 시도한다.
    Returns: (levels_set, match_method) or None
    """
    # 1) 알려진 spaCy 오복원 보정
    if word in SPACY_LEMMA_FIXES:
        fixed = SPACY_LEMMA_FIXES[word]
        if fixed in cefr_map:
            return cefr_map[fixed], f"fix:{fixed}"

    # 2) 지문 내 실제 형태(forms)로 매칭 (예: specie -> species, datum -> data, clothe -> clothes)
    for fm in forms:
        fl = fm.lower()
        if fl in cefr_map:
            return cefr_map[fl], f"form:{fl}"

    # 3) -ing 동명사/명사형 어간 복구 (예: thinking -> think, processing -> process, pricing -> price)
    if word.endswith("ing") and len(word) > 5:
        stem = word[:-3]
        candidates = [stem, stem + "e"]
        if len(stem) >= 3 and stem[-1] == stem[-2]:
            candidates.append(stem[:-1])
        for cand in candidates:
            if cand in cefr_map:
                return cefr_map[cand], f"ing:{cand}"

    # 4) -ly 부사 어간 복구 (예: evolutionary가 아닌 순수 -ly 파생 부사 -> 형용사)
    if word.endswith("ly") and len(word) > 5:
        stem = word[:-2]
        candidates = [stem]
        if stem.endswith("i"):
            candidates.append(stem[:-1] + "y")
        if word.endswith("ally"):
            candidates.append(word[:-4] + "al")
        for cand in candidates:
            if cand in cefr_map:
                return cefr_map[cand], f"ly:{cand}"

    # 5) -ness / -ment / -ity 명사 파생형 (선택적 복구 X — 파생어는 난이도가 다를 수 있어 과도한 복구 지양)
    return None


def score_to_tier(score: float | None) -> tuple[str, str]:
    """산술평균 난이도 점수를 (파일명용 티어 키, 표시용 레이블)로 변환한다."""
    if score is None:
        return "unlisted", "Unlisted (미분류)"
    if score <= 1.5:
        return "level_1_A1", "Lv1 A1 (1.0~1.5 · 초등/입문)"
    if score <= 2.5:
        return "level_2_A2", "Lv2 A2 (1.5초과~2.5 · 중학 기초)"
    if score <= 3.5:
        return "level_3_B1", "Lv3 B1 (2.5초과~3.5 · 수능 기본)"
    if score <= 4.5:
        return "level_4_B2", "Lv4 B2 (3.5초과~4.5 · 수능 핵심)"
    if score <= 5.5:
        return "level_5_C1", "Lv5 C1 (4.5초과~5.5 · 수능 고난도)"
    return "level_6_C2", "Lv6 C2 (5.5초과~6.0 · 최상급)"


def write_word_csv(path: Path, rows: list[dict]) -> None:
    """분류된 단어 리스트를 CSV(UTF-8-SIG)로 저장한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "Rank",
        "Word",
        "LevelScore",
        "CEFR_Levels",
        "MatchType",
        "Tier",
        "Count",
        "DocFreq",
        "UnglossedDocs",
        "GlossedDocs",
        "POS",
        "Forms",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rank, item in enumerate(rows, start=1):
            score_str = (
                ""
                if item["level_score"] is None
                else f"{item['level_score']:.2f}".rstrip("0").rstrip(".")
            )
            writer.writerow(
                {
                    "Rank": rank,
                    "Word": item["word"],
                    "LevelScore": score_str,
                    "CEFR_Levels": ", ".join(item["cefr_levels"]),
                    "MatchType": item["match_type"],
                    "Tier": item["tier_label"],
                    "Count": item["count"],
                    "DocFreq": item["doc_freq"],
                    "UnglossedDocs": item.get("unglossed_doc_freq", item["doc_freq"]),
                    "GlossedDocs": item.get("glossed_doc_freq", 0),
                    "POS": item["pos"],
                    "Forms": ", ".join(item["forms"]),
                }
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="기출 빈출 단어에 CEFR-J + Octanove + Oxford 5000 + NAWL 난이도를 부여하고 스마트 별표 필터 및 1~3단계 정제를 수행합니다."
    )
    parser.add_argument(
        "--input-json",
        type=Path,
        default=BASE_DIR / "output" / "word_frequency.json",
        help="Extract/run.py가 생성한 word_frequency.json 경로",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=BASE_DIR / "output" / "cefr",
        help="분류 결과 저장 폴더 (기본값: Extract/output/cefr)",
    )
    parser.add_argument(
        "--min-unlisted-freq",
        type=int,
        default=2,
        help="미분류 단어 중 4단계(LLM 태깅) 후보로 남길 최소 빈도 (기본값: 2)",
    )
    return parser


def load_llm_tags() -> dict[str, float | str]:
    """4단계 LLM 태깅 사전(llm_tagged_cefr.json)을 로드한다."""
    if not LLM_TAGGED_JSON.exists():
        return {}
    return json.loads(LLM_TAGGED_JSON.read_text(encoding="utf-8"))


def numeric_score_to_cefr_labels(score: float) -> list[str]:
    """숫자 점수(예: 4, 4.5, 5)를 표시용 CEFR 라벨 리스트로 변환한다."""
    low = int(score)
    if abs(score - low) < 1e-6 and low in NUM_TO_CEFR:
        return [NUM_TO_CEFR[low]]
    high = min(low + 1, 6)
    labels = []
    if low in NUM_TO_CEFR:
        labels.append(NUM_TO_CEFR[low])
    if high in NUM_TO_CEFR and high != low:
        labels.append(NUM_TO_CEFR[high])
    return labels


def main() -> None:
    args = build_parser().parse_args()

    if not args.input_json.exists():
        raise FileNotFoundError(
            f"입력 JSON을 찾을 수 없습니다: {args.input_json}\n"
            "먼저 `python Extract/run.py`를 실행해 주세요."
        )

    cefr_map = load_cefr_map()
    nawl_set = load_nawl_set()
    llm_tags = load_llm_tags()
    freq_payload = json.loads(args.input_json.read_text(encoding="utf-8"))
    words_data: list[dict] = freq_payload["words"]

    classified: list[dict] = []
    by_tier: dict[str, list[dict]] = defaultdict(list)
    noise_excluded: list[dict] = []
    gloss_only_excluded: list[dict] = []
    gloss_survived: list[dict] = []
    unlisted_candidates: list[dict] = []
    unlisted_single_doc: list[dict] = []

    match_stats = defaultdict(int)
    multi_level_count = 0

    for item in words_data:
        word = item["word"]
        forms = item["forms"]
        glossed_docs = item.get("glossed_doc_freq", 0)
        unglossed_docs = item.get("unglossed_doc_freq", item["doc_freq"])

        levels: list[int] = []
        score: float | None = None
        cefr_labels: list[str] = []
        match_type = "unlisted"

        # 1단계-A: 직접 CEFR 매칭 (CEFR-J + Octanove + Oxford 5000)
        if word in cefr_map:
            levels = sorted(cefr_map[word])
            score = round(sum(levels) / len(levels), 2)
            cefr_labels = [NUM_TO_CEFR[n] for n in levels]
            match_type = "direct_cefr"
            match_stats["direct_cefr"] += 1
            if len(levels) >= 2:
                multi_level_count += 1
        else:
            # 2단계: 노이즈(접두사 조각 / according to 잔여물 등) 체크
            is_accord_noise = (
                word == "accord"
                and all(f.lower() in {"according", "accorded"} for f in forms)
            )
            if word in UNLISTED_NOISE or is_accord_noise:
                noise_excluded.append(
                    {
                        "word": word,
                        "count": item["count"],
                        "doc_freq": item["doc_freq"],
                        "unglossed_doc_freq": unglossed_docs,
                        "glossed_doc_freq": glossed_docs,
                        "pos": item["pos"],
                        "forms": forms,
                        "level_score": None,
                        "cefr_levels": [],
                        "match_type": "noise_excluded",
                        "tier_key": "noise",
                        "tier_label": "Noise (접두사/약어 제외)",
                    }
                )
                match_stats["noise_excluded"] += 1
                continue

            # 1단계-B: 2차 자동 매칭 (forms / 오복원 / -ing / -ly)
            sec = resolve_secondary_cefr(word, forms, cefr_map)
            if sec is not None:
                sec_levels, reason = sec
                levels = sorted(sec_levels)
                score = round(sum(levels) / len(levels), 2)
                cefr_labels = [NUM_TO_CEFR[n] for n in levels]
                match_type = f"secondary({reason})"
                match_stats["secondary_cefr"] += 1
                if len(levels) >= 2:
                    multi_level_count += 1
            # 1단계-C: NAWL 대학 학술 어휘 보조 매칭 (B2/C1 중간값 4.5 부여)
            elif word in nawl_set or any(f.lower() in nawl_set for f in forms):
                score = 4.5
                cefr_labels = ["NAWL(B2/C1)"]
                match_type = "nawl_academic"
                match_stats["nawl_academic"] += 1
            else:
                # 스마트 별표 각주 필터: 매번 별표가 달렸고 별표 없이 출제된 적이 0회인 미분류 단어만 제외
                if glossed_docs > 0 and unglossed_docs == 0:
                    gloss_only_excluded.append(
                        {
                            "word": word,
                            "count": item["count"],
                            "doc_freq": item["doc_freq"],
                            "unglossed_doc_freq": unglossed_docs,
                            "glossed_doc_freq": glossed_docs,
                            "pos": item["pos"],
                            "forms": forms,
                            "level_score": None,
                            "cefr_levels": [],
                            "match_type": "gloss_only_excluded",
                            "tier_key": "gloss_only",
                            "tier_label": "GlossOnly (매번 별표 각주 출제)",
                        }
                    )
                    match_stats["gloss_only_excluded"] += 1
                    continue

                # 4단계: LLM 검수 태깅 적용 (DocFreq >= 2 미분류 625개)
                if word in llm_tags:
                    tag = llm_tags[word]
                    if tag == "SKIP":
                        noise_excluded.append(
                            {
                                "word": word,
                                "count": item["count"],
                                "doc_freq": item["doc_freq"],
                                "unglossed_doc_freq": unglossed_docs,
                                "glossed_doc_freq": glossed_docs,
                                "pos": item["pos"],
                                "forms": forms,
                                "level_score": None,
                                "cefr_levels": [],
                                "match_type": "llm_skip",
                                "tier_key": "noise",
                                "tier_label": "Noise (고유명사/약어/조각 제외)",
                            }
                        )
                        match_stats["llm_skip"] += 1
                        continue
                    elif isinstance(tag, str) and tag.startswith("MERGE:"):
                        target = tag.split(":", 1)[1].strip().lower()
                        if target in cefr_map:
                            levels = sorted(cefr_map[target])
                            score = round(sum(levels) / len(levels), 2)
                            cefr_labels = [NUM_TO_CEFR[n] for n in levels]
                            match_type = f"llm_merge({target})"
                            match_stats["llm_merge"] += 1
                            if len(levels) >= 2:
                                multi_level_count += 1
                        else:
                            match_stats["unlisted"] += 1
                    elif isinstance(tag, (int, float)):
                        score = round(float(tag), 2)
                        cefr_labels = numeric_score_to_cefr_labels(score)
                        match_type = "llm_cefr"
                        match_stats["llm_cefr"] += 1
                else:
                    match_stats["unlisted"] += 1

        tier_key, tier_label = score_to_tier(score)
        entry = {
            "word": word,
            "count": item["count"],
            "doc_freq": item["doc_freq"],
            "unglossed_doc_freq": unglossed_docs,
            "glossed_doc_freq": glossed_docs,
            "pos": item["pos"],
            "forms": forms,
            "level_score": score,
            "cefr_levels": cefr_labels,
            "match_type": match_type,
            "tier_key": tier_key,
            "tier_label": tier_label,
        }
        classified.append(entry)
        by_tier[tier_key].append(entry)

        if glossed_docs > 0 and unglossed_docs > 0 and match_type in ("llm_cefr", "unlisted"):
            gloss_survived.append(entry)

        # 남은 미분류 단어 분리 (DocFreq >= 2 vs DocFreq == 1)
        if score is None:
            if item["doc_freq"] >= 2 and item["count"] >= args.min_unlisted_freq:
                unlisted_candidates.append(entry)
            else:
                unlisted_single_doc.append(entry)

    matched = [x for x in classified if x["level_score"] is not None]

    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    tier_dir = out_dir / "by_level"
    tier_dir.mkdir(parents=True, exist_ok=True)

    # 결과 저장
    write_word_csv(out_dir / "all_classified.csv", classified)
    write_word_csv(out_dir / "excluded_noise.csv", noise_excluded)
    write_word_csv(out_dir / "excluded_gloss_only.csv", gloss_only_excluded)
    write_word_csv(out_dir / "unlisted_candidates.csv", unlisted_candidates)
    write_word_csv(out_dir / "unlisted_single_doc.csv", unlisted_single_doc)
    (out_dir / "unlisted_candidates_words.txt").write_text(
        "\n".join(x["word"] for x in unlisted_candidates),
        encoding="utf-8",
    )

    for tier_key, rows in sorted(by_tier.items()):
        write_word_csv(tier_dir / f"{tier_key}.csv", rows)

    (out_dir / "all_classified.json").write_text(
        json.dumps(
            {
                "meta": {
                    "source_json": str(args.input_json),
                    "dictionaries": [
                        CEFRJ_CSV.name,
                        OCTANOVE_CSV.name,
                        OXFORD5K_CSV.name,
                        NAWL_JSON.name,
                        LLM_TAGGED_JSON.name,
                    ],
                    "cefr_vocab_size": len(cefr_map),
                    "nawl_vocab_size": len(nawl_set),
                    "llm_tagged_size": len(llm_tags),
                    "total_input_words": len(words_data),
                    "noise_excluded": len(noise_excluded),
                    "gloss_only_excluded": len(gloss_only_excluded),
                    "matched_total": len(matched),
                    "match_breakdown": dict(match_stats),
                    "multi_level_averaged_words": multi_level_count,
                    "unlisted_docfreq_ge2": len(unlisted_candidates),
                    "unlisted_single_doc": len(unlisted_single_doc),
                    "tier_counts": {k: len(v) for k, v in sorted(by_tier.items())},
                },
                "words": classified,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 콘솔 요약
    print("=" * 74)
    print(f"통합 사전 크기             : CEFR {len(cefr_map):,}개 + NAWL {len(nawl_set):,}개 + LLM 태깅 {len(llm_tags):,}개")
    print(f"입력 기출 단어 수          : {len(words_data):,}개 (각주 줄 제거 후 순수 본문 기준)")
    print(f"  [분류 완료 합계]         : {len(matched):,}개 ({len(matched)/len(words_data)*100:.1f}%)")
    print(f"    - 1차 직접 CEFR        : {match_stats['direct_cefr']:,}개 (다중레벨 평균 {multi_level_count:,}개)")
    print(f"    - 2차 자동 복구        : {match_stats['secondary_cefr']:,}개 (forms/-ing/-ly/오복원)")
    print(f"    - NAWL 학술 매칭       : {match_stats['nawl_academic']:,}개 (4.5점 B2/C1 부여)")
    print(f"    - 4단계 LLM 태깅       : {match_stats['llm_cefr']:,}개 (DocFreq>=2 미분류 분류)")
    print(f"    - 4단계 오복원 병합    : {match_stats['llm_merge']:,}개 (taxis->tax, contexts->context 등)")
    print(f"  [제외 합계]              : {len(noise_excluded) + len(gloss_only_excluded):,}개")
    print(f"    - 접두사/약어/고유명사 : {len(noise_excluded):,}개 (excluded_noise.csv)")
    print(f"    - 매번 별표 각주 전용  : {len(gloss_only_excluded):,}개 (excluded_gloss_only.csv)")
    print(f"  [남은 미분류]            : {len(unlisted_candidates) + len(unlisted_single_doc):,}개")
    print(f"    - DocFreq >= 2 미분류  : {len(unlisted_candidates):,}개 (목표: 0개)")
    print(f"    - DocFreq == 1 (1회성) : {len(unlisted_single_doc):,}개 (unlisted_single_doc.csv)")
    print("=" * 74)
    print("[최종 난이도 티어별 분포 (아직 기초 단어 미제거)]")
    for tk in [
        "level_1_A1",
        "level_2_A2",
        "level_3_B1",
        "level_4_B2",
        "level_5_C1",
        "level_6_C2",
    ]:
        rows = by_tier.get(tk, [])
        if not rows:
            continue
        samples = ", ".join(f"{r['word']}({r['level_score']})" for r in rows[:5])
        print(f"  {rows[0]['tier_label']:<30} : {len(rows):5,}개 | 예: {samples}")

    print("\n[저장 완료]")
    print(f"  - 전체 통합 분류표  : {out_dir / 'all_classified.csv'}")
    print(f"  - 레벨별 CSV 폴더   : {tier_dir}")
    print(f"  - 별표 전용 제외    : {out_dir / 'excluded_gloss_only.csv'}")
    print(f"  - 노이즈 제외       : {out_dir / 'excluded_noise.csv'}")
    print(f"  - 1개 시험 미분류   : {out_dir / 'unlisted_single_doc.csv'}")


if __name__ == "__main__":
    main()
