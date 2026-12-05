"""
Kokoro-82M (Apache 2.0) 기반 전체 영단어 원어민 MP3 일괄 생성기.

특징:
  - 100% 오픈소스 (Kokoro-82M, Apache 2.0) — 상업적(유료 앱) 이용 무료·무제한 허용
  - data/*.js 전체 덱에서 고유 영단어를 자동 추출해 audio/words/<slug>.mp3로 저장
  - 미국 여성 원어민 음성(af_heart) + 48kbps 모노 MP3(iOS/Android/웹 100% 호환)
  - 이미 생성된 MP3는 자동 스킵 (중단 시 이어받기 지원)

실행 예시:
    python Extract/generate_word_audio_kokoro.py
    python Extract/generate_word_audio_kokoro.py --workers 2 --bitrate 48
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
from multiprocessing import Pool
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPO_DIR = BASE_DIR.parent
DATA_DIR = REPO_DIR / "data"
MODEL_DIR = BASE_DIR / "tts_models"
OUT_DIR = REPO_DIR / "audio" / "words"

_SLUG_RE = re.compile(r"[^a-z0-9-]")

# 워커 프로세스별 전역 인스턴스
_WORKER_KOKORO = None
_WORKER_VOICE = "af_heart"
_WORKER_LANG = "en-us"
_WORKER_SPEED = 0.98
_WORKER_BITRATE = 48
_WORKER_OUT_DIR = OUT_DIR


_WIN_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def word_to_slug(word: str) -> str:
    slug = _SLUG_RE.sub("_", word.strip().lower())
    if slug in _WIN_RESERVED:
        slug += "_"
    return slug


_WORD_FIELD_RE = re.compile(r'"?word"?\s*:\s*"([^"]+)"')


def load_all_unique_words() -> list[str]:
    words: set[str] = set()
    for path in sorted(DATA_DIR.glob("*.js")):
        text = path.read_text(encoding="utf-8")
        for m in _WORD_FIELD_RE.finditer(text):
            w = m.group(1).strip().lower()
            if w:
                words.add(w)
    return sorted(words)


def _register_windows_cuda_dlls() -> None:
    if os.name != "nt":
        return
    import site
    paths: list[str] = []
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        nv_root = Path(sp) / "nvidia"
        if nv_root.is_dir():
            for bin_dir in nv_root.glob("*/bin"):
                if bin_dir.is_dir():
                    s = str(bin_dir)
                    paths.append(s)
                    try:
                        os.add_dll_directory(s)
                    except OSError:
                        pass
    if paths:
        os.environ["PATH"] = os.pathsep.join(paths) + os.pathsep + os.environ.get("PATH", "")


def _init_worker(model_path: str, voices_path: str, voice: str, lang: str, speed: float, bitrate: int, out_dir: str) -> None:
    global _WORKER_KOKORO, _WORKER_VOICE, _WORKER_LANG, _WORKER_SPEED, _WORKER_BITRATE, _WORKER_OUT_DIR
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    _register_windows_cuda_dlls()
    from kokoro_onnx import Kokoro

    _WORKER_KOKORO = Kokoro(model_path, voices_path)
    _WORKER_VOICE = voice
    _WORKER_LANG = lang
    _WORKER_SPEED = speed
    _WORKER_BITRATE = bitrate
    _WORKER_OUT_DIR = Path(out_dir)


def _synthesize_one(word: str) -> tuple[str, int, str]:
    import lameenc
    import numpy as np

    slug = word_to_slug(word)
    out_path = _WORKER_OUT_DIR / f"{slug}.mp3"
    if out_path.exists() and out_path.stat().st_size > 256:
        return word, out_path.stat().st_size, "skip"

    try:
        audio, sr = _WORKER_KOKORO.create(
            word,
            voice=_WORKER_VOICE,
            speed=_WORKER_SPEED,
            lang=_WORKER_LANG,
        )
        pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        enc = lameenc.Encoder()
        enc.set_bit_rate(_WORKER_BITRATE)
        enc.set_in_sample_rate(sr)
        enc.set_channels(1)
        enc.set_quality(5)
        mp3_bytes = enc.encode(pcm) + enc.flush()
        tmp_path = out_path.with_suffix(".mp3.tmp")
        tmp_path.write_bytes(mp3_bytes)
        tmp_path.replace(out_path)
        return word, len(mp3_bytes), "ok"
    except Exception as e:
        return word, 0, f"err:{e}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Kokoro-82M 영단어 MP3 일괄 생성기")
    parser.add_argument("--voice", default="af_heart", help="Kokoro 음성 ID (기본값: af_heart 미국 여성)")
    parser.add_argument("--lang", default="en-us", help="언어 코드 (기본값: en-us)")
    parser.add_argument("--speed", type=float, default=0.98, help="재생 속도 (기본값: 0.98)")
    parser.add_argument("--bitrate", type=int, default=48, help="MP3 비트레이트 kbps (기본값: 48)")
    parser.add_argument("--workers", type=int, default=2, help="병렬 워커 프로세스 수 (기본값: 2)")
    parser.add_argument("--limit", type=int, default=0, help="테스트용 최대 생성 개수 (0=전체)")
    args = parser.parse_args()

    model_path = MODEL_DIR / "kokoro-v1.0.onnx"
    voices_path = MODEL_DIR / "voices-v1.0.bin"
    if not model_path.exists() or not voices_path.exists():
        raise FileNotFoundError(f"Kokoro 모델 파일이 없습니다: {MODEL_DIR}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    all_words = load_all_unique_words()

    todo = [
        w
        for w in all_words
        if not (OUT_DIR / f"{word_to_slug(w)}.mp3").exists()
        or (OUT_DIR / f"{word_to_slug(w)}.mp3").stat().st_size <= 256
    ]
    if args.limit > 0:
        todo = todo[: args.limit]

    already = len(all_words) - len(todo)
    print(
        f"전체 고유 단어: {len(all_words):,}개 | 기존 완료: {already:,}개 | 생성 대상: {len(todo):,}개 "
        f"(voice={args.voice}, {args.bitrate}kbps MP3, workers={args.workers})",
        flush=True,
    )
    if not todo:
        print("모든 단어 오디오가 이미 생성되어 있습니다.", flush=True)
        return

    t0 = time.time()
    ok_cnt = 0
    err_cnt = 0
    total_bytes = 0

    with Pool(
        processes=args.workers,
        initializer=_init_worker,
        initargs=(
            str(model_path),
            str(voices_path),
            args.voice,
            args.lang,
            args.speed,
            args.bitrate,
            str(OUT_DIR),
        ),
    ) as pool:
        for idx, (word, nbytes, status) in enumerate(
            pool.imap_unordered(_synthesize_one, todo, chunksize=8), 1
        ):
            if status == "ok":
                ok_cnt += 1
                total_bytes += nbytes
            elif status.startswith("err:"):
                err_cnt += 1
                print(f"  [오류] {word}: {status}", flush=True)

            if idx % 100 == 0 or idx == len(todo):
                elapsed = time.time() - t0
                rate = idx / max(elapsed, 0.1)
                eta_min = (len(todo) - idx) / max(rate, 0.01) / 60
                print(
                    f"  진행 {idx:,}/{len(todo):,} ({idx/len(todo)*100:.1f}%) | "
                    f"속도 {rate:.2f}단어/초 | 누적 {total_bytes/1024/1024:.1f} MB | 남은 약 {eta_min:.1f}분",
                    flush=True,
                )

    print(
        f"\n[완료] 성공 {ok_cnt:,}개 / 오류 {err_cnt}개 / 총 용량 {total_bytes/1024/1024:.1f} MB -> {OUT_DIR}",
        flush=True,
    )


if __name__ == "__main__":
    main()
