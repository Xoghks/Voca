"""
Gemini 4 Hydrogen (reasoning_effort="medium") API를 사용해
신규 수능 영단어 2,726개의 뜻(meaning), 품사(pos), 예문(example), 해석(exampleKo),
미등록 발음기호(phonetic)를 배치 자동 생성하고 4중 검증 후
최종 1~4단계 앱용 JS 덱 파일까지 빌드하는 스크립트.

특징:
  - Google OpenAI 호환 엔드포인트 (Authorization: Bearer $GOOGLE_API_KEY) 사용
  - JSONL 체크포인트(enriched_cache.jsonl) 실시간 저장 -> 중단 시 이어받기 지원
  - HTTP 429 / 5xx 자동 지수 백오프 재시도
  - 4중 검증(단어 일치 / 한글 뜻 / 예문 내 단어 포함 / 한글 해석) + 누락 단어 자동 재요청
  - 완료 시 기존 재사용 1,431개 + 신규 2,726개 통합 -> 4단계 최종 JS/CSV/JSON 생성

사용 예시:
    python Extract/enrich_vocab_gemini.py
    python Extract/enrich_vocab_gemini.py --batch-size 35 --workers 3
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STAGES_DIR = BASE_DIR / "output" / "stages"
MASTER_JSON = STAGES_DIR / "master_vocab.json"
TODO_JSON = STAGES_DIR / "todo_enrich.json"
CACHE_JSONL = STAGES_DIR / "enriched_cache.jsonl"
DECKS_DIR = STAGES_DIR / "decks"

API_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
DEFAULT_MODEL = "gemini-4-hydrogen"
DEFAULT_EFFORT = "medium"

SYSTEM_PROMPT = """You are an expert Korean CSAT (수능 영어) vocabulary editor.
For each requested English word, return a JSON object with a single key "items" containing an array of objects in the EXACT same order and with the EXACT same "word" spelling.

Each object MUST have these exact keys:
- "word": exact lowercase input word (do NOT change spelling)
- "phonetic": US IPA wrapped in slashes like "/rɪˈspɑndənt/" (keep the provided phonetic if given; generate accurate US IPA if empty)
- "pos": concise English abbreviation ("n.", "v.", "adj.", "adv.", or combined like "n., v.")
- "meaning": concise, accurate Korean CSAT meaning(s), 1~3 comma-separated meanings (e.g. "제공하다, 공급하다")
- "example": 1 natural, clear CSAT-level English sentence (10~22 words) that uses the target word (or its natural inflected form) clearly in context
- "exampleKo": natural, accurate Korean translation of the example sentence

Rules:
- Return ONLY valid JSON. No markdown fences, no commentary.
- Every single requested word MUST appear in "items".
"""

STAGES_META = [
    (1, "suneung_lv1", "suneung_lv1_basic.js", "수능 1단계 (4~5등급 · 기초 필수)"),
    (2, "suneung_lv2", "suneung_lv2_core.js", "수능 2단계 (3등급 · 수능 기본)"),
    (3, "suneung_lv3", "suneung_lv3_advanced.js", "수능 3단계 (2등급 · 수능 핵심)"),
    (4, "suneung_lv4", "suneung_lv4_killer.js", "수능 4단계 (1등급 · 킬러·고난도)"),
]

_KR_RE = re.compile(r"[가-힣]")
_LOCK = threading.Lock()


def load_cache(cache_path: Path) -> dict[str, dict]:
    """완료된 체크포인트 JSONL을 읽어 word -> entry dict 반환."""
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
    """스레드 안전하게 체크포인트 JSONL에 결과 추가."""
    with _LOCK:
        with cache_path.open("a", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")


def validate_entry(item: dict, req_meta: dict) -> tuple[bool, str]:
    """4중 자동 검증: 단어 일치, 한글 뜻, 예문 포함, 한글 해석, 발음기호."""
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

    # 예문에 타겟 단어(또는 지문 형태/어간)가 실제로 포함됐는지 확인
    ex_low = example.lower()
    forms = [f.lower() for f in req_meta.get("forms", [])]
    stem = expected[: max(3, len(expected) - 2)]
    if expected not in ex_low and not any(f in ex_low for f in forms) and stem not in ex_low:
        return False, f"target word '{expected}' not found in example"

    # 기존 CMUdict 발음기호가 있으면 우선 유지 (할루시네이션 방지)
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


def call_gemini_batch(
    batch: list[dict],
    api_key: str,
    model: str,
    effort: str,
    max_retries: int = 6,
) -> list[dict]:
    """Gemini 4 Hydrogen API 호출 (429/5xx 지수 백오프 재시도 포함)."""
    lines = []
    for idx, w in enumerate(batch, 1):
        ph = w["phonetic"] if w["phonetic"] else "MISSING_GENERATE_IPA"
        forms_hint = ", ".join(w.get("forms", [])[:3])
        lines.append(f"{idx}. word={w['word']} | pos_hint={w['pos']} | phonetic={ph} | forms={forms_hint}")

    user_prompt = (
        f"Generate Korean CSAT vocabulary entries for these {len(batch)} words:\n"
        + "\n".join(lines)
    )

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
            # 혹시 마크다운 코드펜스가 감싸져 있으면 제거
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
                wait = min(60, (2 ** attempt) + 2)
                print(f"  [재시도 {attempt}/{max_retries}] HTTP {e.code} -> {wait}초 대기 ({err_body[:80]})", flush=True)
                time.sleep(wait)
                continue
            raise RuntimeError(f"HTTP {e.code}: {err_body}") from e
        except Exception as e:
            wait = min(30, 3 * attempt)
            print(f"  [재시도 {attempt}/{max_retries}] 예외({type(e).__name__}: {e}) -> {wait}초 대기", flush=True)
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
    """배치 1개 호출 + 4중 검증 + 체크포인트 저장."""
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
        f"[배치 {batch_idx:02d}/{total_batches:02d}] 성공 {len(valid_entries)}/{len(batch)}"
        + (f" (재시도 대상 {len(failed)}개)" if failed else " ✓"),
        flush=True,
    )
    return len(valid_entries), len(failed), failed


def export_final_decks(master_path: Path, cache: dict[str, dict]) -> None:
    """재사용 1,431개 + 신규 생성 2,726개를 통합해 최종 마스터 및 4단계 JS/CSV/JSON 출력."""
    master_payload = json.loads(master_path.read_text(encoding="utf-8"))
    words: list[dict] = master_payload["words"]

    complete_words: list[dict] = []
    still_missing: list[str] = []

    for w in words:
        key = w["word"].lower()
        if not w["reused"] and key in cache:
            c = cache[key]
            w["phonetic"] = c["phonetic"] or w["phonetic"]
            w["pos"] = c["pos"] or w["pos"]
            w["meaning"] = c["meaning"]
            w["example"] = c["example"]
            w["exampleKo"] = c["exampleKo"]
            w["enriched_by"] = DEFAULT_MODEL
        elif not w["reused"]:
            still_missing.append(key)
        else:
            w["enriched_by"] = f"reused:{w['reused_from']}"
        complete_words.append(w)

    # 1. 마스터 통합 JSON / CSV 저장
    master_out_json = STAGES_DIR / "master_vocab_complete.json"
    master_out_json.write_text(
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

    master_out_csv = STAGES_DIR / "master_vocab_complete.csv"
    with master_out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        fieldnames = [
            "Rank", "Word", "LevelScore", "CEFR", "Stages", "Count", "DocFreq",
            "Source", "Phonetic", "POS", "Meaning", "Example", "ExampleKo",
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
                    "Count": item["count"],
                    "DocFreq": item["doc_freq"],
                    "Source": item["enriched_by"],
                    "Phonetic": item["phonetic"],
                    "POS": item["pos"],
                    "Meaning": item["meaning"],
                    "Example": item["example"],
                    "ExampleKo": item["exampleKo"],
                }
            )

    # 2. 앱 호환 4단계 JS 덱 파일 생성 (window.VOCAB_DECKS.push 형식)
    DECKS_DIR.mkdir(parents=True, exist_ok=True)
    print("\n[최종 4단계 앱용 JS 덱 생성 완료]")
    for st_id, deck_key, filename, title in STAGES_META:
        stage_words = [w for w in complete_words if st_id in w["stages"] and w["meaning"]]
        js_items = [
            {
                "id": idx,
                "word": w["word"],
                "phonetic": w["phonetic"],
                "pos": w["pos"],
                "meaning": w["meaning"],
                "example": w["example"],
                "exampleKo": w["exampleKo"],
            }
            for idx, w in enumerate(stage_words, 1)
        ]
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
        print(f"  - {title:<34}: {len(js_items):4,}개 -> {out_js}")

    print(f"\n[통합 완료] 전체 {len(complete_words):,}개 중 완료 {len(complete_words)-len(still_missing):,}개 / 미완료 {len(still_missing)}개")


def main() -> None:
    parser = argparse.ArgumentParser(description="Gemini 4 Hydrogen 배치 영단어 뜻/예문/해석 생성기")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini 모델 ID")
    parser.add_argument("--effort", default=DEFAULT_EFFORT, help="reasoning_effort (low/medium/high)")
    parser.add_argument("--batch-size", type=int, default=35, help="배치당 단어 수 (기본값: 35)")
    parser.add_argument("--workers", type=int, default=3, help="병렬 워커 수 (기본값: 3)")
    args = parser.parse_args()

    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY 또는 GEMINI_API_KEY 환경변수가 필요합니다.")

    todo_all: list[dict] = json.loads(TODO_JSON.read_text(encoding="utf-8"))
    cache = load_cache(CACHE_JSONL)

    remaining = [w for w in todo_all if w["word"].lower() not in cache]
    print(f"총 신규 대상: {len(todo_all):,}개 | 캐시 완료: {len(cache):,}개 | 남은 작업: {len(remaining):,}개", flush=True)

    # 최대 3라운드 (1라운드 전체 배치 + 누락/검증실패 단어 자동 보완 라운드)
    for round_no in range(1, 4):
        if not remaining:
            break
        bs = args.batch_size if round_no == 1 else min(20, args.batch_size)
        batches = [remaining[i : i + bs] for i in range(0, len(remaining), bs)]
        print(f"\n=== 라운드 {round_no}: {len(remaining):,}개 단어 ({len(batches)}배치, workers={args.workers}) ===", flush=True)

        next_failed: list[dict] = []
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
                _ok, _fail, failed_items = fut.result()
                next_failed.extend(failed_items)

        cache = load_cache(CACHE_JSONL)
        remaining = [w for w in todo_all if w["word"].lower() not in cache]
        print(f"라운드 {round_no} 종료 -> 누적 완료: {len(cache):,}/{len(todo_all):,} (남은 {len(remaining)}개)", flush=True)

    export_final_decks(MASTER_JSON, cache)


if __name__ == "__main__":
    main()
