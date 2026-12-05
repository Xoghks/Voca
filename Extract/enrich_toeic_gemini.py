"""
클린 룸 토익 3단계(600 / 750 / 900) 단어장 LLM 배치 생성 및 앱용 JS 덱 빌더.

특징:
  - 토익 다의어(비즈니스 뜻 최우선, 단어당 1카드에 핵심 뜻 2~3개) 전용 시스템 프롬프트
  - Google OpenAI 호환 엔드포인트 (Authorization: Bearer $GOOGLE_API_KEY)
  - --dry-run 옵션으로 API 호출 없이 정확한 배치 수·토큰·비용 견적 확인 가능
  - JSONL 체크포인트(enriched_cache.jsonl) 실시간 저장 -> 중단 시 이어받기 지원
  - HTTP 429 / 5xx 자동 지수 백오프 재시도 + 4중 자동 검증
  - 완료 시 data/ 호환 3단계 JS 덱 파일(toeic_lv1_600.js, toeic_lv2_750.js, toeic_lv3_900.js) 자동 빌드

사용 예시:
    # 1. API 호출 없이 비용 견적만 확인
    python Extract/enrich_toeic_gemini.py --dry-run

    # 2. 실제 배치 생성 실행
    python Extract/enrich_toeic_gemini.py --batch-size 35 --workers 3
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STAGES_DIR = BASE_DIR / "output" / "toeic_stages"
MASTER_JSON = STAGES_DIR / "master_vocab.json"
TODO_JSON = STAGES_DIR / "todo_enrich.json"
CACHE_JSONL = STAGES_DIR / "enriched_cache.jsonl"
DECKS_DIR = STAGES_DIR / "decks"

API_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
DEFAULT_MODEL = "gemini-4-hydrogen"
DEFAULT_EFFORT = "medium"

# 직전 수능 파이프라인 실측 기준 (gemini-4-hydrogen, reasoning_effort="medium", 2,726단어 -> 약 2,300원)
BASELINE_SUNEUNG_WORDS = 2726
BASELINE_SUNEUNG_KRW = 2300.0

SYSTEM_PROMPT = """You are an expert Korean TOEIC (토익) business English vocabulary editor.
For each requested English word, return a JSON object with a single key "items" containing an array of objects in the EXACT same order and with the EXACT same "word" spelling.

Each object MUST have these exact keys:
- "word": exact lowercase input word (do NOT change spelling)
- "phonetic": US IPA wrapped in slashes like "/ɪɡˈzekjətɪv/" (keep the provided phonetic if given; generate accurate US IPA if empty)
- "pos": concise English abbreviation matching the primary TOEIC business usage(s) ("n.", "v.", "adj.", "adv.", or combined like "n., v.")
- "meaning": concise, accurate Korean TOEIC business meaning(s), 2~3 comma-separated meanings prioritized by TOEIC exam frequency
- "example": 1 natural, clear TOEIC Part 5/6/7 style business English sentence (10~20 words; office, email, meeting, contract, shipping, HR, finance, or travel context) that clearly demonstrates the target word's TOEIC meaning
- "exampleKo": natural, accurate Korean business translation of the example sentence

CRITICAL TOEIC POLYSEMY RULES:
- Prioritize TOEIC business/workplace meanings over elementary everyday meanings!
  - Example: "address" -> "다루다, 해결하다, 연설하다" (NOT just "주소")
  - Example: "minute" -> "회의록, 분" (include "회의록"!)
  - Example: "subject" -> "~의 대상이 되는, ~을 조건으로 하는, 주제"
  - Example: "cover" -> "비용을 충당하다, 다루다, 보상하다"
  - Example: "account" -> "계좌, 거래처, 설명하다"
  - Example: "book" -> "예약하다, 장부"
  - Example: "board" -> "이사회, 탑승하다"
  - Example: "charge" -> "요금, 청구하다, 책임"
- When a word is marked [POLYSEMY_PRIORITY], you MUST lead with its TOEIC business meaning(s) and write the example sentence using that business sense.

Rules:
- Return ONLY valid JSON. No markdown fences, no commentary.
- Every single requested word MUST appear in "items".
"""

STAGES_META = [
    (1, "toeic_lv1", "toeic_lv1_600.js", "토익 600"),
    (2, "toeic_lv2", "toeic_lv2_750.js", "토익 750"),
    (3, "toeic_lv3", "toeic_lv3_900.js", "토익 900"),
]

_KR_RE = re.compile(r"[가-힣]")
_LOCK = threading.Lock()


def load_cache(cache_path: Path) -> dict[str, dict]:
    cached: dict[str, dict] = {}
    if not cache_path.exists():
        return cached
    with cache_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                w = str(obj.get("word", "")).strip().lower()
                if w:
                    cached[w] = obj
            except json.JSONDecodeError:
                continue
    return cached


def append_cache(cache_path: Path, entries: list[dict]) -> None:
    with _LOCK:
        with cache_path.open("a", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")


def validate_entry(item: dict, req_meta: dict) -> tuple[bool, str]:
    """4중 자동 검증: 단어 일치, 한글 뜻, 예문 내 단어 포함, 한글 해석, 발음기호."""
    word = str(item.get("word", "")).strip().lower()
    expected = req_meta["word"].lower()
    if word != expected:
        return False, f"word mismatch ({word} != {expected})"

    meaning = str(item.get("meaning", "")).strip()
    example = str(item.get("example", "")).strip()
    example_ko = str(item.get("exampleKo", "")).strip()
    pos = str(item.get("pos", "")).strip()
    phonetic = str(item.get("phonetic", "")).strip()

    if not meaning or not _KR_RE.search(meaning):
        return False, "invalid meaning"
    if not example or len(example.split()) < 4:
        return False, "invalid example"
    if not example_ko or not _KR_RE.search(example_ko):
        return False, "invalid exampleKo"
    if not pos:
        return False, "missing pos"

    ex_low = example.lower()
    stem = expected[: max(3, len(expected) - 2)]
    if expected not in ex_low and stem not in ex_low:
        return False, f"target word '{expected}' not found in example"

    # CMUdict 발음기호가 있으면 우선 유지 (할루시네이션 방지)
    if req_meta.get("phonetic"):
        item["phonetic"] = req_meta["phonetic"]
    elif not phonetic.startswith("/"):
        item["phonetic"] = f"/{phonetic.strip('/')}/" if phonetic else ""

    item["word"] = expected
    item["pos"] = pos
    item["meaning"] = meaning
    item["example"] = example
    item["exampleKo"] = example_ko
    return True, "ok"


def build_user_prompt(batch: list[dict]) -> str:
    lines = []
    for idx, w in enumerate(batch, 1):
        ph = w["phonetic"] if w["phonetic"] else "MISSING_GENERATE_IPA"
        pos_hint = w.get("pos_hint") or ""
        poly_tag = " [POLYSEMY_PRIORITY]" if w.get("polysemy_protected") else ""
        lines.append(
            f"{idx}. word={w['word']} | pos_hint={pos_hint} | phonetic={ph}{poly_tag}"
        )
    return (
        f"Generate Korean TOEIC business vocabulary entries for these {len(batch)} words:\n"
        + "\n".join(lines)
    )


def call_gemini_batch(
    batch: list[dict],
    api_key: str,
    model: str,
    effort: str,
    max_retries: int = 6,
) -> list[dict]:
    user_prompt = build_user_prompt(batch)
    payload = {
        "model": model,
        "reasoning_effort": effort,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    body = json.dumps(payload).encode("utf-8")

    for attempt in range(1, max_retries + 1):
        req = urllib.request.Request(
            API_URL,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            content = raw["choices"][0]["message"]["content"].strip()
            if content.startswith("```"):
                content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.S)
            parsed = json.loads(content)
            items = parsed.get("items", []) if isinstance(parsed, dict) else parsed
            if not isinstance(items, list):
                raise ValueError("Response 'items' is not a list")
            return items
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="ignore")[:300]
            except Exception:
                pass
            if e.code in (429, 500, 502, 503, 504):
                wait = min(60, (2**attempt) + 2)
                print(
                    f"  [재시도 {attempt}/{max_retries}] HTTP {e.code} -> {wait}초 대기 ({err_body[:80]})",
                    flush=True,
                )
                time.sleep(wait)
                continue
            raise RuntimeError(f"HTTP {e.code}: {err_body}") from e
        except Exception as e:
            wait = min(30, 3 * attempt)
            print(
                f"  [재시도 {attempt}/{max_retries}] 예외({type(e).__name__}: {e}) -> {wait}초 대기",
                flush=True,
            )
            time.sleep(wait)

    return []


def process_batch(
    batch_idx: int,
    total_batches: int,
    batch: list[dict],
    api_key: str,
    model: str,
    effort: str,
    cache_path: Path,
) -> tuple[int, int, list[dict]]:
    req_by_word = {w["word"].lower(): w for w in batch}
    raw_items = call_gemini_batch(batch, api_key, model, effort)

    valid_entries: list[dict] = []
    matched_words: set[str] = set()

    for it in raw_items:
        w = str(it.get("word", "")).strip().lower()
        if w in req_by_word and w not in matched_words:
            ok, _reason = validate_entry(it, req_by_word[w])
            if ok:
                valid_entries.append(
                    {
                        "word": it["word"],
                        "phonetic": it["phonetic"],
                        "pos": it["pos"],
                        "meaning": it["meaning"],
                        "example": it["example"],
                        "exampleKo": it["exampleKo"],
                    }
                )
                matched_words.add(w)

    if valid_entries:
        append_cache(cache_path, valid_entries)

    failed = [w for w in batch if w["word"].lower() not in matched_words]
    print(
        f"[배치 {batch_idx:03d}/{total_batches:03d}] 성공 {len(valid_entries)}/{len(batch)}"
        + (f" (재시도 대상 {len(failed)}개)" if failed else " ✓"),
        flush=True,
    )
    return len(valid_entries), len(failed), failed


def export_final_decks(master_path: Path, cache: dict[str, dict], model: str) -> None:
    master_payload = json.loads(master_path.read_text(encoding="utf-8"))
    words: list[dict] = master_payload["words"]

    complete_words: list[dict] = []
    still_missing: list[str] = []

    for w in words:
        key = w["word"].lower()
        if key in cache:
            c = cache[key]
            w["phonetic"] = c["phonetic"] or w["phonetic"]
            w["pos"] = c["pos"] or w["pos"]
            w["meaning"] = c["meaning"]
            w["example"] = c["example"]
            w["exampleKo"] = c["exampleKo"]
            w["enriched_by"] = model
        else:
            still_missing.append(key)
        complete_words.append(w)

    # 1. 마스터 통합 JSON / CSV
    (STAGES_DIR / "master_vocab_complete.json").write_text(
        json.dumps(
            {
                "meta": {
                    **master_payload["meta"],
                    "complete_count": len(complete_words) - len(still_missing),
                    "still_missing_count": len(still_missing),
                },
                "words": complete_words,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    with (STAGES_DIR / "master_vocab_complete.csv").open("w", encoding="utf-8-sig", newline="") as f:
        fieldnames = [
            "Rank", "Word", "LevelScore", "CEFR", "Stages", "Sources",
            "PolysemyProtected", "Phonetic", "POS", "Meaning", "Example", "ExampleKo",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rank, item in enumerate(complete_words, 1):
            writer.writerow(
                {
                    "Rank": rank,
                    "Word": item["word"],
                    "LevelScore": f"{item['level_score']:.2f}".rstrip("0").rstrip("."),
                    "CEFR": "/".join(item["cefr_levels"]),
                    "Stages": ",".join(str(s) for s in item["stages"]),
                    "Sources": "+".join(item["sources"]),
                    "PolysemyProtected": "Y" if item.get("polysemy_protected") else "",
                    "Phonetic": item["phonetic"],
                    "POS": item["pos"],
                    "Meaning": item["meaning"],
                    "Example": item["example"],
                    "ExampleKo": item["exampleKo"],
                }
            )

    # 2. 앱 호환 3단계 JS 덱 파일 생성 (window.VOCAB_DECKS.push 형식)
    #    다의어(polysemy_protected=True) 단어에는 `polysemy: true` 플래그를 별도 부착해
    #    추후 앱에서 다의어 전용 확인/퀴즈 흐름으로 분기할 수 있도록 준비
    DECKS_DIR.mkdir(parents=True, exist_ok=True)
    print("\n[최종 3단계 앱용 JS 덱 생성 완료]")
    for st_id, deck_key, filename, title in STAGES_META:
        stage_words = [w for w in complete_words if st_id in w["stages"] and w["meaning"]]
        js_items = []
        poly_in_stage = 0
        for idx, w in enumerate(stage_words, 1):
            entry = {
                "id": idx,
                "word": w["word"],
                "phonetic": w["phonetic"],
                "pos": w["pos"],
                "meaning": w["meaning"],
                "example": w["example"],
                "exampleKo": w["exampleKo"],
            }
            if w.get("polysemy_protected"):
                entry["polysemy"] = True
                poly_in_stage += 1
            js_items.append(entry)
        deck_obj = {
            "key": deck_key,
            "title": title,
            "words": js_items,
        }
        js_code = (
            "window.VOCAB_DECKS = window.VOCAB_DECKS || [];\n\n"
            f"window.VOCAB_DECKS.push({json.dumps(deck_obj, ensure_ascii=False, indent=2)});\n"
        )
        out_js = DECKS_DIR / filename
        out_js.write_text(js_code, encoding="utf-8")
        print(f"  - {title:<12} ({filename}): {len(js_items):4,}개 (다의어 플래그 {poly_in_stage:3,}개) -> {out_js}")

    # 3. 다의어 전용 별도 목록 저장 (추후 앱 다의어 체크 화면 설계·검수용)
    poly_words = [w for w in complete_words if w.get("polysemy_protected") and w["meaning"]]
    (STAGES_DIR / "polysemy_words.json").write_text(
        json.dumps(
            {"count": len(poly_words), "words": poly_words},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    with (STAGES_DIR / "polysemy_words.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["Word", "Stages", "LevelScore", "POS", "Meaning", "Example", "ExampleKo"],
        )
        writer.writeheader()
        for w in poly_words:
            writer.writerow(
                {
                    "Word": w["word"],
                    "Stages": ",".join(str(s) for s in w["stages"]),
                    "LevelScore": w["level_score"],
                    "POS": w["pos"],
                    "Meaning": w["meaning"],
                    "Example": w["example"],
                    "ExampleKo": w["exampleKo"],
                }
            )
    print(f"  - 다의어 별도 목록 (polysemy_words.json/.csv): {len(poly_words):,}개")

    print(
        f"\n[통합 완료] 전체 {len(complete_words):,}개 중 완료 {len(complete_words)-len(still_missing):,}개 / 미완료 {len(still_missing)}개"
    )


def print_dry_run_estimate(remaining: list[dict], batch_size: int, model: str, effort: str) -> None:
    """API 호출 없이 배치 수·예상 토큰·직전 수능 실측 비례 비용 견적 출력."""
    n = len(remaining)
    batches = math.ceil(n / batch_size) if n else 0
    poly_cnt = sum(1 for w in remaining if w.get("polysemy_protected"))
    ipa_miss = sum(1 for w in remaining if not w.get("phonetic"))

    # 프롬프트 토큰 추정 (영문/한글 혼합 평균 3.5 chars/token 보수적 계산)
    sys_tokens = len(SYSTEM_PROMPT) / 3.5
    sample_user = build_user_prompt(remaining[: min(batch_size, n)]) if n else ""
    user_tokens_per_batch = len(sample_user) / 3.5
    est_input_tokens = int(batches * (sys_tokens + user_tokens_per_batch))
    # 출력 JSON: 단어당 약 85~100 출력 토큰 + reasoning(medium) 포함 추정
    est_output_tokens = n * 95

    # 직전 수능 실측(2,726단어 ≈ 2,300원, 약 0.844원/단어) 비례 견적
    krw_per_word = BASELINE_SUNEUNG_KRW / BASELINE_SUNEUNG_WORDS
    # 토익 프롬프트가 다의어 지시문만큼 약간 길어 +5% 여유 계수 포함 범위 제시
    est_krw_base = n * krw_per_word
    est_krw_high = est_krw_base * 1.10

    print("=" * 68)
    print("[DRY-RUN] API 호출 없음 · 토익 단어장 배치 생성 견적서")
    print("=" * 68)
    print(f"모델 / 설정         : {model} (reasoning_effort={effort})")
    print(f"생성 대상 단어 수   : {n:,}개 (다의어 우선 {poly_cnt:,}개 / IPA 신규 생성 {ipa_miss:,}개)")
    print(f"배치 크기 / 횟수    : {batch_size}단어 × {batches:,}배치 (재시도 포함 약 {int(batches*1.05):,}회)")
    print(f"추정 입력 토큰      : 약 {est_input_tokens:,} tokens")
    print(f"추정 출력 토큰(JSON): 약 {est_output_tokens:,} tokens (+ reasoning tokens)")
    print("-" * 68)
    print(f"직전 수능 실측 기준 : {BASELINE_SUNEUNG_WORDS:,}단어 ≈ {BASELINE_SUNEUNG_KRW:,.0f}원 ({krw_per_word:.2f}원/단어)")
    print(f"이번 토익 예상 비용 : 약 {est_krw_base:,.0f}원 ~ {est_krw_high:,.0f}원 (환율/재시도 포함)")
    print("=" * 68)


def main() -> None:
    parser = argparse.ArgumentParser(description="클린 룸 토익 3단계 Gemini 배치 생성기")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini 모델 ID")
    parser.add_argument("--effort", default=DEFAULT_EFFORT, help="reasoning_effort (low/medium/high)")
    parser.add_argument("--batch-size", type=int, default=35, help="배치당 단어 수 (기본값: 35)")
    parser.add_argument("--workers", type=int, default=3, help="병렬 워커 수 (기본값: 3)")
    parser.add_argument("--dry-run", action="store_true", help="API를 호출하지 않고 견적만 출력")
    args = parser.parse_args()

    todo_all: list[dict] = json.loads(TODO_JSON.read_text(encoding="utf-8"))
    cache = load_cache(CACHE_JSONL)
    remaining = [w for w in todo_all if w["word"].lower() not in cache]

    if args.dry_run:
        print_dry_run_estimate(remaining, args.batch_size, args.model, args.effort)
        return

    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY 또는 GEMINI_API_KEY 환경변수가 필요합니다.")

    print(
        f"총 신규 대상: {len(todo_all):,}개 | 캐시 완료: {len(cache):,}개 | 남은 작업: {len(remaining):,}개",
        flush=True,
    )

    for round_no in range(1, 4):
        if not remaining:
            break
        bs = args.batch_size if round_no == 1 else min(20, args.batch_size)
        batches = [remaining[i : i + bs] for i in range(0, len(remaining), bs)]
        print(
            f"\n=== 라운드 {round_no}: {len(remaining):,}개 단어 ({len(batches)}배치, workers={args.workers}) ===",
            flush=True,
        )

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = [
                pool.submit(
                    process_batch,
                    idx,
                    len(batches),
                    b,
                    api_key,
                    args.model,
                    args.effort,
                    CACHE_JSONL,
                )
                for idx, b in enumerate(batches, 1)
            ]
            for fut in as_completed(futs):
                fut.result()

        cache = load_cache(CACHE_JSONL)
        remaining = [w for w in todo_all if w["word"].lower() not in cache]
        print(
            f"라운드 {round_no} 종료 -> 누적 완료: {len(cache):,}/{len(todo_all):,} (남은 {len(remaining)}개)",
            flush=True,
        )

    export_final_decks(MASTER_JSON, cache, args.model)


if __name__ == "__main__":
    main()
