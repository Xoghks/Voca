"""
4단계(4~5등급 / 3등급 / 2등급 / 1등급) 수능 빈출 단어장 사전 구축 스크립트.

수행 작업:
  1. all_classified.json에서 대중 공개 기준 필터 적용
     - CEFR 매칭 완료 (level_score 존재)
     - 2개 이상 다른 시험에 출제 (doc_freq >= 2)
     - 초등 기초(A1 포함) 제외
  2. 경계값(2.5 / 3.5 / 4.5) 공유 4단계 세분화:
     - 1단계 (4~5등급 탈출 · 기초 필수): 2.0 <= score <= 2.5
     - 2단계 (3등급 완성 · 수능 기본)  : 2.5 <= score <= 3.5
     - 3단계 (2등급 안정 · 수능 핵심)  : 3.5 <= score <= 4.5
     - 4단계 (1등급 완성 · 킬러/고난도): 4.5 <= score <= 6.0
  3. 기존 앱 데이터(data/suneung.js, toeic.js, verbs.js, toefl.js)에서
     이미 작성된 단어(phonetic, pos, meaning, example, exampleKo) 자동 재사용
  4. 신규 단어는 eng_to_ipa(CMUdict)로 발음기호(/.../) 자동 채우기

사용 예시:
    python Extract/prepare_stages.py
"""

from __future__ import annotations

import csv
import json
import subprocess
from pathlib import Path

import eng_to_ipa as ipa

BASE_DIR = Path(__file__).resolve().parent
REPO_DIR = BASE_DIR.parent
DATA_DIR = REPO_DIR / "data"
INPUT_JSON = BASE_DIR / "output" / "cefr" / "all_classified.json"
OUT_DIR = BASE_DIR / "output" / "stages"

# 재사용 우선순위: 수능 > 토익 > 동사 > 토플
EXISTING_JS_FILES = [
    ("suneung.js", DATA_DIR / "suneung.js"),
    ("toeic.js", DATA_DIR / "toeic.js"),
    ("verbs.js", DATA_DIR / "verbs.js"),
    ("toefl.js", DATA_DIR / "toefl.js"),
]

STAGES = [
    {
        "id": 1,
        "key": "stage_1_lv45",
        "title": "1단계 · 4~5등급 탈출 (기초 필수)",
        "min_score": 2.0,
        "max_score": 2.5,
    },
    {
        "id": 2,
        "key": "stage_2_lv3",
        "title": "2단계 · 3등급 완성 (수능 기본)",
        "min_score": 2.5,
        "max_score": 3.5,
    },
    {
        "id": 3,
        "key": "stage_3_lv2",
        "title": "3단계 · 2등급 안정 (수능 핵심)",
        "min_score": 3.5,
        "max_score": 4.5,
    },
    {
        "id": 4,
        "key": "stage_4_lv1",
        "title": "4단계 · 1등급 완성 (킬러·고난도)",
        "min_score": 4.5,
        "max_score": 6.0,
    },
]

SPACY_POS_TO_APP = {
    "NOUN": "n.",
    "VERB": "v.",
    "ADJ": "adj.",
    "ADV": "adv.",
}


def load_existing_vocab_via_node() -> dict[str, dict]:
    """Node.js로 기존 data/*.js 덱을 정확하게 파싱해 word(소문자) -> 항목 매핑 반환."""
    existing: dict[str, dict] = {}
    js_loader = """
const fs = require('fs');
const vm = require('vm');
const file = process.argv[1];
const sandbox = { window: { VOCAB_DECKS: [] } };
vm.runInNewContext(fs.readFileSync(file, 'utf8'), sandbox);
const decks = sandbox.window.VOCAB_DECKS || [];
const words = decks.flatMap(d => d.words || []);
process.stdout.write(JSON.stringify(words));
"""
    for name, path in EXISTING_JS_FILES:
        if not path.exists():
            continue
        res = subprocess.run(
            ["node", "-e", js_loader, str(path)],
            capture_output=True,
            text=True,
            check=True,
        )
        words = json.loads(res.stdout)
        for item in words:
            w = str(item.get("word", "")).strip().lower()
            if not w or w in existing:
                continue
            # 필수 필드가 모두 채워져 있을 때만 재사용
            if item.get("meaning") and item.get("example") and item.get("exampleKo"):
                existing[w] = {
                    "word": w,
                    "phonetic": str(item.get("phonetic") or "").strip(),
                    "pos": str(item.get("pos") or "").strip(),
                    "meaning": str(item.get("meaning") or "").strip(),
                    "example": str(item.get("example") or "").strip(),
                    "exampleKo": str(item.get("exampleKo") or "").strip(),
                    "reused_from": name,
                }
    return existing


def get_ipa_phonetic(word: str, forms: list[str]) -> str:
    """eng_to_ipa(CMUdict)로 발음기호(/.../)를 생성한다. 미등록 시 빈 문자열 반환."""
    raw = ipa.convert(word)
    if raw and "*" not in raw:
        return f"/{raw}/"
    # 혹시 원형 표기가 특이한 경우(예: specie -> species) 첫 형태 시도
    for fm in forms:
        raw_fm = ipa.convert(fm)
        if raw_fm and "*" not in raw_fm:
            return f"/{raw_fm}/"
    return ""


def write_stage_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "Rank",
        "Word",
        "LevelScore",
        "CEFR",
        "Stages",
        "Count",
        "DocFreq",
        "ReusedFrom",
        "Phonetic",
        "POS",
        "Meaning",
        "Example",
        "ExampleKo",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rank, item in enumerate(rows, start=1):
            writer.writerow(
                {
                    "Rank": rank,
                    "Word": item["word"],
                    "LevelScore": f"{item['level_score']:.2f}".rstrip("0").rstrip("."),
                    "CEFR": "/".join(item["cefr_levels"]),
                    "Stages": ",".join(str(s) for s in item["stages"]),
                    "Count": item["count"],
                    "DocFreq": item["doc_freq"],
                    "ReusedFrom": item["reused_from"],
                    "Phonetic": item["phonetic"],
                    "POS": item["pos"],
                    "Meaning": item["meaning"],
                    "Example": item["example"],
                    "ExampleKo": item["exampleKo"],
                }
            )


def main() -> None:
    if not INPUT_JSON.exists():
        raise FileNotFoundError(f"분류 JSON이 없습니다: {INPUT_JSON}")

    existing_vocab = load_existing_vocab_via_node()
    all_words: list[dict] = json.loads(INPUT_JSON.read_text(encoding="utf-8"))["words"]

    # 대중 공개 기준 풀: CEFR 매칭 + DocFreq >= 2 + A1(초등 기초) 제외
    pool = [
        w
        for w in all_words
        if w["level_score"] is not None
        and w["doc_freq"] >= 2
        and "A1" not in w["cefr_levels"]
    ]

    master: list[dict] = []
    reused_count = 0
    new_count = 0
    ipa_filled_new = 0
    ipa_missing_new = 0

    for item in pool:
        word = item["word"]
        score = float(item["level_score"])
        forms = item.get("forms", [])

        assigned_stages = [
            st["id"]
            for st in STAGES
            if st["min_score"] <= score <= st["max_score"]
        ]

        if word in existing_vocab:
            ex = existing_vocab[word]
            phonetic = ex["phonetic"] or get_ipa_phonetic(word, forms)
            entry = {
                "word": word,
                "level_score": score,
                "cefr_levels": item["cefr_levels"],
                "stages": assigned_stages,
                "count": item["count"],
                "doc_freq": item["doc_freq"],
                "forms": forms,
                "reused": True,
                "reused_from": ex["reused_from"],
                "phonetic": phonetic,
                "pos": ex["pos"] or SPACY_POS_TO_APP.get(item["pos"], "n."),
                "meaning": ex["meaning"],
                "example": ex["example"],
                "exampleKo": ex["exampleKo"],
            }
            reused_count += 1
        else:
            phonetic = get_ipa_phonetic(word, forms)
            if phonetic:
                ipa_filled_new += 1
            else:
                ipa_missing_new += 1

            entry = {
                "word": word,
                "level_score": score,
                "cefr_levels": item["cefr_levels"],
                "stages": assigned_stages,
                "count": item["count"],
                "doc_freq": item["doc_freq"],
                "forms": forms,
                "reused": False,
                "reused_from": "",
                "phonetic": phonetic,
                "pos": SPACY_POS_TO_APP.get(item["pos"], "n."),
                "meaning": "",
                "example": "",
                "exampleKo": "",
            }
            new_count += 1

        master.append(entry)

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 마스터 파일 저장 (4,157개 전체)
    (OUT_DIR / "master_vocab.json").write_text(
        json.dumps(
            {
                "meta": {
                    "total_unique_words": len(master),
                    "reused_from_existing_js": reused_count,
                    "need_enrichment": new_count,
                    "new_words_ipa_auto_filled": ipa_filled_new,
                    "new_words_ipa_missing": ipa_missing_new,
                    "stages": [
                        {
                            "id": st["id"],
                            "key": st["key"],
                            "title": st["title"],
                            "range": [st["min_score"], st["max_score"]],
                            "word_count": sum(1 for m in master if st["id"] in m["stages"]),
                            "reused_count": sum(
                                1 for m in master if st["id"] in m["stages"] and m["reused"]
                            ),
                            "todo_count": sum(
                                1 for m in master if st["id"] in m["stages"] and not m["reused"]
                            ),
                        }
                        for st in STAGES
                    ],
                },
                "words": master,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    write_stage_csv(OUT_DIR / "master_vocab.csv", master)

    # 2. 단계별 파일 저장 (CSV + JSON)
    stage_summaries = []
    for st in STAGES:
        rows = [m for m in master if st["id"] in m["stages"]]
        r_cnt = sum(1 for x in rows if x["reused"])
        t_cnt = len(rows) - r_cnt
        stage_summaries.append((st, len(rows), r_cnt, t_cnt))
        write_stage_csv(OUT_DIR / f"{st['key']}.csv", rows)
        (OUT_DIR / f"{st['key']}.json").write_text(
            json.dumps(
                {
                    "key": st["key"],
                    "title": st["title"],
                    "range": [st["min_score"], st["max_score"]],
                    "total": len(rows),
                    "reused": r_cnt,
                    "todo": t_cnt,
                    "words": rows,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    # 3. 신규 채워야 할 단어 목록 저장 (todo_enrich.json / .csv)
    todo_rows = [m for m in master if not m["reused"]]
    write_stage_csv(OUT_DIR / "todo_enrich.csv", todo_rows)
    (OUT_DIR / "todo_enrich.json").write_text(
        json.dumps(todo_rows, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 콘솔 요약
    print("=" * 76)
    print(f"최종 4단계 고유 단어 풀 : {len(master):,}개 (DocFreq >= 2, A1 초등 제외)")
    print(f"  - 기존 data/*.js 재사용: {reused_count:,}개 ({reused_count/len(master)*100:.1f}%) -> 뜻/예문/해석 완료")
    print(f"  - 신규 작성 필요       : {new_count:,}개 ({new_count/len(master)*100:.1f}%)")
    print(f"    └ 발음기호 자동 완료 : {ipa_filled_new:,}개 ({ipa_filled_new/new_count*100:.1f}%)")
    print(f"    └ 발음기호 미등록    : {ipa_missing_new:,}개 (CMUdict 미수록 신조어/파생어)")
    print("=" * 76)
    print(f"{'단계':<32} | {'총 단어':>6} | {'재사용완료':>8} | {'신규필요':>6}")
    print("-" * 76)
    for st, total, r_cnt, t_cnt in stage_summaries:
        print(f"{st['title']:<32} | {total:6,} | {r_cnt:8,} | {t_cnt:6,}")

    # 발음기호 미등록 샘플
    missing_ipa_samples = [m["word"] for m in todo_rows if not m["phonetic"]][:15]
    print(f"\n[발음기호 미등록 샘플 ({ipa_missing_new}개 중 15개)]: {', '.join(missing_ipa_samples)}")
    print("\n[저장 완료]")
    print(f"  - 마스터 통합표   : {OUT_DIR / 'master_vocab.csv'} / .json")
    print(f"  - 1~4단계 파일    : {OUT_DIR / 'stage_1_lv45.csv'} ~ stage_4_lv1.csv (.json 포함)")
    print(f"  - 신규 작업 목록  : {OUT_DIR / 'todo_enrich.csv'} / .json ({len(todo_rows):,}개)")


if __name__ == "__main__":
    main()
