"""
클린 룸(Clean-Room) 상용 출시용 토익 3단계(600 / 750 / 900) 단어장 사전 구축 스크립트.

사용 소스 (모두 상업적 이용 허용 라이선스):
  - 단어 풀: NGSL 1.2 + TSL 1.2 + BSL 1.2 (CC BY-SA 4.0, newgeneralservicelist.com)
  - 난이도: CEFR-J 1.5 (상업·연구 무료, 출처 표기) + Octanove C1/C2 1.0 (CC BY-SA 4.0)
    * Oxford 5000 (OUP 저작권) 및 시중 출판사 PDF / 기존 data/toeic.js 일절 미사용
  - 발음기호: eng_to_ipa (CMUdict, BSD 2-Clause)

핵심 설계:
  1. 토익 다의어 보호: A1 일상 뜻과 B1~C1 비즈니스 뜻이 공존하는 핵심 다의어
     (address, minute, subject, book, cover, board, charge 등)는 A1 필터에서 구제하고
     polysemy_protected=True 플래그를 부여해 LLM 생성 시 토익 비즈니스 뜻을 최우선 반영.
  2. 경계값 공유(Bridge) 3단계 세분화:
     - 1단계 (토익 600): 2.0 <= level_score <= 3.0 (A2 ~ B1)
     - 2단계 (토익 750): 3.0 <= level_score <= 4.0 (B1 ~ B2)
     - 3단계 (토익 900): 4.0 <= level_score <= 6.0 (B2 ~ C1/C2)

실행 예시:
    python Extract/build_toeic_stages.py
    python Extract/build_toeic_stages.py --bsl-max-band 2
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from pathlib import Path

import eng_to_ipa as ipa

BASE_DIR = Path(__file__).resolve().parent
TOEIC_DATA_DIR = BASE_DIR / "toeic_data"
CEFR_DATA_DIR = BASE_DIR / "cefr_data"
OUT_DIR = BASE_DIR / "output" / "toeic_stages"

LEVEL_TO_NUM = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6}
NUM_TO_LEVEL_ORDER = ["A1", "A2", "B1", "B2", "C1", "C2"]

STAGES = [
    {
        "id": 1,
        "key": "toeic_lv1",
        "file_stem": "stage_1_600",
        "deck_file": "toeic_lv1_600.js",
        "title": "토익 600",
        "label": "토익 1단계 (600점대 · 입문·기본 비즈니스)",
        "min_score": 2.0,
        "max_score": 3.0,
    },
    {
        "id": 2,
        "key": "toeic_lv2",
        "file_stem": "stage_2_750",
        "deck_file": "toeic_lv2_750.js",
        "title": "토익 750",
        "label": "토익 2단계 (750점대 · 중급 핵심·Part 5/6)",
        "min_score": 3.0,
        "max_score": 4.0,
    },
    {
        "id": 3,
        "key": "toeic_lv3",
        "file_stem": "stage_3_900",
        "deck_file": "toeic_lv3_900.js",
        "title": "토익 900",
        "label": "토익 3단계 (900+ · 고득점·Part 7 변별)",
        "min_score": 4.0,
        "max_score": 6.0,
    },
]

# 기능어/대명사/접두사 조각/약어 등 단어장 노이즈 제외
NOISE_WORDS = {
    "a", "an", "the", "be", "am", "is", "are", "was", "were", "been",
    "i", "me", "my", "mine", "myself", "you", "your", "yours", "yourself",
    "he", "him", "his", "himself", "she", "her", "hers", "herself",
    "it", "its", "itself", "we", "us", "our", "ours", "ourselves",
    "they", "them", "their", "theirs", "themselves",
    "this", "that", "these", "those", "who", "whom", "whose", "which", "what",
    "and", "or", "but", "if", "so", "as", "at", "by", "for", "from", "in",
    "into", "of", "off", "on", "onto", "out", "over", "to", "up", "with",
    "do", "does", "did", "have", "has", "had", "can", "could", "may", "might",
    "must", "shall", "should", "would", "not", "no", "yes", "ok", "okay",
    "mister", "mr", "mrs", "ms", "miss", "dr", "sir", "madam",
    "non", "pre", "sub", "mid", "ex", "anti", "co", "multi", "mini", "semi",
    "re", "un", "de", "dis", "pro", "post-", "e-book", "cellphone",
    "distractor", "o'clock", "tv", "cd", "dvd", "pc", "id", "am", "pm",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "eleven", "twelve", "hundred", "thousand", "million", "billion",
    "hello", "hi", "bye", "goodbye", "please", "thank", "thanks", "sorry",
    "beta", "par", "et", "al", "etc", "ie", "eg", "vs",
}

# 일상 뜻은 A1/초등 기초이지만 토익에서 비즈니스 다의어로 초빈출되는 핵심 어휘 화이트리스트
TOEIC_POLYSEMY_WHITELIST = {
    "account", "address", "advance", "appreciate", "article", "attend",
    "balance", "bill", "board", "book", "branch", "capital", "chair",
    "charge", "check", "claim", "clear", "close", "collect", "company",
    "conduct", "contract", "cover", "credit", "current", "custom", "deal",
    "deliver", "deposit", "direct", "discount", "draft", "draw", "due",
    "duty", "enter", "even", "express", "facility", "feature", "figure",
    "file", "fine", "firm", "flat", "floor", "forward", "fund", "grant",
    "ground", "handle", "head", "hold", "host", "house", "interest",
    "issue", "launch", "lead", "leave", "line", "list", "load", "mail",
    "major", "mark", "market", "match", "matter", "mean", "measure",
    "meet", "mind", "minute", "model", "monitor", "move", "note", "notice",
    "object", "observe", "offer", "open", "operate", "order", "pack",
    "panel", "paper", "park", "part", "pass", "pay", "permit", "place",
    "plan", "plant", "point", "policy", "position", "post", "power",
    "practice", "present", "press", "print", "process", "produce", "profit",
    "project", "promote", "property", "public", "quarter", "quote", "raise",
    "range", "rate", "reach", "record", "refer", "regard", "register",
    "regular", "release", "remain", "remove", "rent", "report", "represent",
    "reserve", "rest", "return", "review", "right", "rise", "room", "round",
    "route", "rule", "run", "sale", "save", "scale", "schedule", "screen",
    "seal", "seat", "second", "section", "secure", "serve", "service",
    "set", "settle", "share", "shift", "ship", "short", "show", "sign",
    "site", "size", "sound", "space", "spare", "spot", "spread", "staff",
    "stage", "stamp", "stand", "standard", "state", "station", "status",
    "stay", "step", "stock", "store", "strike", "subject", "suit", "supply",
    "support", "switch", "table", "target", "task", "tax", "tender", "term",
    "test", "ticket", "tie", "title", "top", "total", "touch", "track",
    "trade", "train", "transfer", "treat", "trial", "trip", "trust", "turn",
    "type", "unit", "use", "value", "view", "voice", "volume", "wage",
    "watch", "wear", "well", "will", "wire", "work", "worth", "yield",
}

CONTENT_POS_MAP = {
    "noun": "n.",
    "verb": "v.",
    "adjective": "adj.",
    "adverb": "adv.",
}

_VALID_WORD_RE = re.compile(r"^[a-z]+(?:-[a-z]+)?$")


def read_text_fallback(path: Path) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    raise UnicodeError(f"파일 인코딩을 읽을 수 없습니다: {path}")


def normalize_word(raw: str) -> str:
    # 악센트 문자 정규화 (예: résumé -> resume, café -> cafe)
    norm = unicodedata.normalize("NFKD", raw.strip().lower())
    ascii_only = norm.encode("ascii", "ignore").decode("ascii")
    return ascii_only.strip()


def load_clean_cefr() -> dict[str, dict]:
    """CEFR-J 1.5 + Octanove C1/C2 1.0만 통합 로드 (Oxford 5000 제외)."""
    cefr_db: dict[str, dict] = {}
    sources = [
        ("CEFR-J", CEFR_DATA_DIR / "cefrj-vocabulary-profile-1.5.csv"),
        ("Octanove", CEFR_DATA_DIR / "octanove-vocabulary-profile-c1c2-1.0.csv"),
    ]
    for src_name, path in sources:
        if not path.exists():
            raise FileNotFoundError(f"CEFR 사전 파일 없음: {path}")
        for row in csv.DictReader(read_text_fallback(path).splitlines()):
            hw = (row.get("headword") or "").strip()
            lv = (row.get("CEFR") or "").strip().upper()
            pos = (row.get("pos") or "").strip().lower()
            if lv not in LEVEL_TO_NUM:
                continue
            for part in hw.split("/"):
                w = normalize_word(part)
                if not w or not _VALID_WORD_RE.match(w):
                    continue
                entry = cefr_db.setdefault(
                    w, {"levels": set(), "pos_levels": [], "sources": set()}
                )
                entry["levels"].add(lv)
                entry["pos_levels"].append((pos, lv))
                entry["sources"].add(src_name)
    return cefr_db


def load_ngsl_tsl_bsl(bsl_max_band: int = 3) -> dict[str, dict]:
    """공식 NGSL 1.2 + TSL 1.2 + BSL 1.2 CSV 통합 로드."""
    pool: dict[str, dict] = {}

    def ensure(w: str) -> dict:
        return pool.setdefault(
            w,
            {
                "word": w,
                "sources": [],
                "tsl_rank": None,
                "bsl_rank": None,
                "bsl_band": None,
                "ngsl_rank": None,
                "best_sfi": 0.0,
            },
        )

    # 1. TSL 1.2 (토익 특화 1,250)
    tsl_path = TOEIC_DATA_DIR / "TSL_12_stats.csv"
    for row in csv.DictReader(read_text_fallback(tsl_path).splitlines()):
        w = normalize_word(row.get("Word") or "")
        if not w or not _VALID_WORD_RE.match(w):
            continue
        item = ensure(w)
        if "TSL" not in item["sources"]:
            item["sources"].append("TSL")
        try:
            item["tsl_rank"] = int(row["TSL Rank"])
            item["best_sfi"] = max(item["best_sfi"], float(row["SFI"]))
        except (ValueError, KeyError):
            pass

    # 2. BSL 1.2 (비즈니스 영어 1,744)
    bsl_path = TOEIC_DATA_DIR / "BSL_120_stats.csv"
    for row in csv.DictReader(read_text_fallback(bsl_path).splitlines()):
        w = normalize_word(row.get("Word") or "")
        if not w or not _VALID_WORD_RE.match(w):
            continue
        try:
            band = int(row["Band"])
        except (ValueError, KeyError):
            band = 3
        if band > bsl_max_band:
            continue
        item = ensure(w)
        if "BSL" not in item["sources"]:
            item["sources"].append("BSL")
        try:
            item["bsl_rank"] = int(row["BSL Rank"])
            item["bsl_band"] = band
            item["best_sfi"] = max(item["best_sfi"], float(row["SFI"]))
        except (ValueError, KeyError):
            pass

    # 3. NGSL 1.2 (기초·핵심 일반영어 2,809)
    ngsl_path = TOEIC_DATA_DIR / "NGSL_12_stats.csv"
    for row in csv.DictReader(read_text_fallback(ngsl_path).splitlines()):
        w = normalize_word(row.get("Lemma") or "")
        if not w or not _VALID_WORD_RE.match(w):
            continue
        item = ensure(w)
        if "NGSL" not in item["sources"]:
            item["sources"].append("NGSL")
        try:
            item["ngsl_rank"] = int(row["SFI Rank"])
            item["best_sfi"] = max(item["best_sfi"], float(row["SFI"]))
        except (ValueError, KeyError):
            pass

    return pool


def infer_pos_hint(cefr_entry: dict | None) -> str:
    if not cefr_entry:
        return ""
    pos_set: list[str] = []
    for raw_pos, _lv in cefr_entry["pos_levels"]:
        mapped = CONTENT_POS_MAP.get(raw_pos)
        if mapped and mapped not in pos_set:
            pos_set.append(mapped)
    return ", ".join(pos_set[:2])


def get_ipa_phonetic(word: str) -> str:
    raw = ipa.convert(word)
    if raw and "*" not in raw:
        return f"/{raw}/"
    return ""


def write_stage_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "Rank",
        "Word",
        "LevelScore",
        "CEFR",
        "Stages",
        "Sources",
        "TSLRank",
        "BSLRank",
        "NGSLRank",
        "PolysemyProtected",
        "Phonetic",
        "POSHint",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rank, item in enumerate(rows, 1):
            writer.writerow(
                {
                    "Rank": rank,
                    "Word": item["word"],
                    "LevelScore": f"{item['level_score']:.2f}".rstrip("0").rstrip("."),
                    "CEFR": "/".join(item["cefr_levels"]),
                    "Stages": ",".join(str(s) for s in item["stages"]),
                    "Sources": "+".join(item["sources"]),
                    "TSLRank": item["tsl_rank"] or "",
                    "BSLRank": item["bsl_rank"] or "",
                    "NGSLRank": item["ngsl_rank"] or "",
                    "PolysemyProtected": "Y" if item["polysemy_protected"] else "",
                    "Phonetic": item["phonetic"],
                    "POSHint": item["pos_hint"],
                }
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="클린 룸 토익 3단계(600/750/900) 단어장 빌더")
    parser.add_argument(
        "--bsl-max-band",
        type=int,
        default=3,
        choices=[0, 1, 2, 3],
        help="BSL 포함 최대 Band (0=BSL 미포함, 1~3=Band 1~N 포함, 기본값: 3)",
    )
    args = parser.parse_args()

    cefr_db = load_clean_cefr()
    raw_pool = load_ngsl_tsl_bsl(bsl_max_band=args.bsl_max_band)

    master_words: list[dict] = []
    dropped_noise = 0
    dropped_a1 = 0
    dropped_non_content = 0
    dropped_unmatched_ngsl = 0
    polysemy_saved = 0
    unmatched_tsl_bsl_kept = 0

    for w, meta in raw_pool.items():
        if len(w) <= 1 or w in NOISE_WORDS:
            dropped_noise += 1
            continue

        cefr_entry = cefr_db.get(w)
        is_whitelisted = w in TOEIC_POLYSEMY_WHITELIST
        in_tsl_or_bsl = ("TSL" in meta["sources"]) or ("BSL" in meta["sources"])

        # CEFR 매칭된 경우
        if cefr_entry:
            levels_sorted = sorted(cefr_entry["levels"], key=lambda x: LEVEL_TO_NUM[x])
            # 순수 기능어(내용어 품사가 전혀 없는 경우) 제외 (화이트리스트 제외)
            has_content_pos = any(p in CONTENT_POS_MAP for p, _ in cefr_entry["pos_levels"])
            if not has_content_pos and not is_whitelisted:
                dropped_non_content += 1
                continue

            has_a1 = "A1" in cefr_entry["levels"]
            non_a1_levels = [lv for lv in levels_sorted if lv != "A1"]

            if has_a1:
                if is_whitelisted:
                    # 토익 핵심 다의어 보호: A1 제외 상위 등급 평균 사용 (없으면 2.5점)
                    if non_a1_levels:
                        score = sum(LEVEL_TO_NUM[lv] for lv in non_a1_levels) / len(non_a1_levels)
                        used_levels = non_a1_levels
                    else:
                        score = 2.5
                        used_levels = ["A2/B1*"]
                    polysemy_saved += 1
                    polysemy_flag = True
                else:
                    dropped_a1 += 1
                    continue
            else:
                score = sum(LEVEL_TO_NUM[lv] for lv in levels_sorted) / len(levels_sorted)
                used_levels = levels_sorted
                polysemy_flag = is_whitelisted
        else:
            # CEFR-J / Octanove 미매칭
            if not in_tsl_or_bsl:
                dropped_unmatched_ngsl += 1
                continue
            # TSL / BSL 전문 비즈니스 어휘는 빈도 순위/밴드 기반 난이도 부여
            unmatched_tsl_bsl_kept += 1
            if meta["tsl_rank"] is not None:
                if meta["tsl_rank"] <= 400:
                    score, used_levels = 3.5, ["TSL-Mid"]
                elif meta["tsl_rank"] <= 850:
                    score, used_levels = 4.0, ["TSL-High"]
                else:
                    score, used_levels = 4.5, ["TSL-Adv"]
            else:
                band = meta["bsl_band"] or 3
                if band == 1:
                    score, used_levels = 3.5, ["BSL-B1"]
                elif band == 2:
                    score, used_levels = 4.0, ["BSL-B2"]
                else:
                    score, used_levels = 4.5, ["BSL-B3"]
            polysemy_flag = is_whitelisted

        # 3단계(600 / 750 / 900) 경계값 공유(Bridge) 배정
        assigned_stages = [
            st["id"]
            for st in STAGES
            if st["min_score"] <= score <= st["max_score"]
        ]
        if not assigned_stages:
            continue

        phonetic = get_ipa_phonetic(w)
        pos_hint = infer_pos_hint(cefr_entry)

        # 우선순위 점수: TSL 포함 > BSL 포함 > NGSL 순 + SFI 높은 순
        priority_group = 0 if "TSL" in meta["sources"] else (1 if "BSL" in meta["sources"] else 2)

        master_words.append(
            {
                "word": w,
                "level_score": round(score, 2),
                "cefr_levels": used_levels,
                "stages": assigned_stages,
                "sources": meta["sources"],
                "tsl_rank": meta["tsl_rank"],
                "bsl_rank": meta["bsl_rank"],
                "bsl_band": meta["bsl_band"],
                "ngsl_rank": meta["ngsl_rank"],
                "best_sfi": round(meta["best_sfi"], 2),
                "priority_group": priority_group,
                "polysemy_protected": polysemy_flag,
                "phonetic": phonetic,
                "pos_hint": pos_hint,
                "pos": pos_hint,
                "meaning": "",
                "example": "",
                "exampleKo": "",
            }
        )

    # 정렬: 토익 핵심(TSL -> BSL -> NGSL) + SFI(빈도) 내림차순
    master_words.sort(key=lambda x: (x["priority_group"], -x["best_sfi"], x["word"]))

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    ipa_filled = sum(1 for w in master_words if w["phonetic"])
    meta_summary = {
        "pipeline": "toeic_clean_room",
        "licenses": {
            "word_pool": "NGSL 1.2 + TSL 1.2 + BSL 1.2 (CC BY-SA 4.0)",
            "cefr": "CEFR-J 1.5 (free commercial w/ citation) + Octanove C1/C2 1.0 (CC BY-SA 4.0)",
            "phonetic": "CMUdict via eng_to_ipa (BSD 2-Clause)",
            "excluded_proprietary": ["oxford-5k.csv", "data/toeic.js", "Code/*.pdf"],
        },
        "bsl_max_band": args.bsl_max_band,
        "raw_pool_total": len(raw_pool),
        "dropped_noise": dropped_noise,
        "dropped_a1": dropped_a1,
        "dropped_non_content": dropped_non_content,
        "dropped_unmatched_ngsl": dropped_unmatched_ngsl,
        "polysemy_a1_rescued": polysemy_saved,
        "unmatched_tsl_bsl_kept": unmatched_tsl_bsl_kept,
        "total_unique_words": len(master_words),
        "ipa_prefilled": ipa_filled,
        "ipa_missing": len(master_words) - ipa_filled,
        "stages": {},
    }

    for st in STAGES:
        st_words = [w for w in master_words if st["id"] in w["stages"]]
        meta_summary["stages"][st["key"]] = {
            "title": st["title"],
            "label": st["label"],
            "score_range": [st["min_score"], st["max_score"]],
            "count": len(st_words),
        }
        (OUT_DIR / f"{st['file_stem']}.json").write_text(
            json.dumps({"meta": st, "count": len(st_words), "words": st_words}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        write_stage_csv(OUT_DIR / f"{st['file_stem']}.csv", st_words)

    # 마스터 & LLM 생성 대기 목록(todo_enrich) 저장
    (OUT_DIR / "master_vocab.json").write_text(
        json.dumps({"meta": meta_summary, "words": master_words}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_stage_csv(OUT_DIR / "master_vocab.csv", master_words)

    todo_list = [
        {
            "word": w["word"],
            "pos_hint": w["pos_hint"],
            "phonetic": w["phonetic"],
            "sources": w["sources"],
            "level_score": w["level_score"],
            "polysemy_protected": w["polysemy_protected"],
        }
        for w in master_words
    ]
    (OUT_DIR / "todo_enrich.json").write_text(
        json.dumps(todo_list, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_stage_csv(OUT_DIR / "todo_enrich.csv", master_words)

    # 리포트 출력
    print("=" * 68)
    print(f"[클린 룸 토익 단어장 사전 구축 완료] (BSL Band <= {args.bsl_max_band})")
    print("=" * 68)
    print(f"원본 통합 풀 (NGSL+TSL+BSL) : {len(raw_pool):,}개")
    print(f"  - 노이즈/기능어 제외      : {dropped_noise + dropped_non_content:,}개")
    print(f"  - 순수 A1 기초 제외       : {dropped_a1:,}개")
    print(f"  - NGSL 미매칭 제외        : {dropped_unmatched_ngsl:,}개")
    print(f"  + 토익 A1 다의어 구제     : {polysemy_saved:,}개 (address, minute, book 등)")
    print(f"  + TSL/BSL 전문어 보존     : {unmatched_tsl_bsl_kept:,}개")
    print("-" * 68)
    print(f"최종 고유 단어 수 (API 대상): {len(master_words):,}개")
    print(f"CMUdict 발음기호 자동 채움  : {ipa_filled:,}개 ({ipa_filled/len(master_words)*100:.1f}%) / 미등록 {len(master_words)-ipa_filled:,}개")
    print("-" * 68)
    for st in STAGES:
        cnt = meta_summary["stages"][st["key"]]["count"]
        print(f"  - {st['label']:<36}: {cnt:4,}개 ({st['min_score']} ~ {st['max_score']})")
    print("-" * 68)
    # 출처별 분포
    c_tsl = sum(1 for w in master_words if "TSL" in w["sources"])
    c_bsl_only = sum(1 for w in master_words if "BSL" in w["sources"] and "TSL" not in w["sources"])
    c_ngsl = sum(1 for w in master_words if "NGSL" in w["sources"])
    print(f"출처 구성: TSL {c_tsl:,}개 | BSL 단독 {c_bsl_only:,}개 | NGSL 핵심 {c_ngsl:,}개")
    print(f"출력 경로: {OUT_DIR}")


if __name__ == "__main__":
    main()
