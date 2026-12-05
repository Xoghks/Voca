"""
기출 지문 영단어 빈출 추출기 실행 스크립트.

사용 예시:
    python run.py
    python run.py --input ./input --output ./output --min-freq 2
    python run.py --engine spacy --model en_core_web_sm --top 30
"""

from __future__ import annotations

import argparse
from pathlib import Path

from extractor import (
    ExtractionConfig,
    collect_input_files,
    extract_word_frequencies,
    save_results,
)

BASE_DIR = Path(__file__).resolve().parent


def load_exclude_words(path: Path | None) -> set[str]:
    """사용자 정의 제외 단어 파일(한 줄에 한 단어)을 읽는다."""
    if path is None or not path.exists():
        return set()
    words = set()
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        w = line.strip().lower()
        if w and not w.startswith("#"):
            words.add(w)
    return words


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="기출 지문(.pdf, .txt)에서 영단어를 추출해 원형 복원 및 빈출 순으로 정렬합니다."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=BASE_DIR / "input",
        help="입력 파일 또는 폴더 경로 (기본값: Extract/input)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=BASE_DIR / "output",
        help="결과 저장 폴더 경로 (기본값: Extract/output)",
    )
    parser.add_argument(
        "--prefix",
        type=str,
        default="word_frequency",
        help="출력 파일명 접두사 (기본값: word_frequency)",
    )
    parser.add_argument(
        "--engine",
        choices=["auto", "spacy", "basic"],
        default="auto",
        help="분석 엔진 선택: auto(spaCy 우선, 미설치 시 basic), spacy, basic (기본값: auto)",
    )
    parser.add_argument(
        "--model",
        type=str,
        default="en_core_web_sm",
        help="spaCy 영어 모델 이름 (기본값: en_core_web_sm)",
    )
    parser.add_argument(
        "--min-length",
        type=int,
        default=2,
        help="추출할 최소 단어 길이 (기본값: 2)",
    )
    parser.add_argument(
        "--min-freq",
        type=int,
        default=1,
        help="결과에 포함할 최소 등장 빈도 (기본값: 1)",
    )
    parser.add_argument(
        "--keep-proper-nouns",
        action="store_true",
        help="고유명사를 제외하지 않고 포함",
    )
    parser.add_argument(
        "--keep-stopwords",
        action="store_true",
        help="관사/전치사 등 불용어(기능어)를 제외하지 않고 포함",
    )
    parser.add_argument(
        "--all-pos",
        action="store_true",
        help="spaCy 모드에서 내용어(명사/동사/형용사/부사) 외 모든 품사 포함",
    )
    parser.add_argument(
        "--keep-even-form",
        action="store_true",
        help="수능 PDF에 홀수형+짝수형이 함께 있을 때 자동 중복 제거를 끄고 전체 페이지 사용",
    )
    parser.add_argument(
        "--exclude-file",
        type=Path,
        default=None,
        help="추가로 제외할 단어 목록 파일 경로 (한 줄에 한 단어)",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=25,
        help="터미널에 미리 볼 상위 단어 개수 (기본값: 25)",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    files = collect_input_files(args.input)
    if not files:
        print(f"[안내] '{args.input}' 경로에 .pdf 또는 .txt 파일이 없습니다.")
        return

    config = ExtractionConfig(
        engine=args.engine,
        spacy_model=args.model,
        min_length=args.min_length,
        min_freq=args.min_freq,
        exclude_proper_nouns=not args.keep_proper_nouns,
        exclude_stopwords=not args.keep_stopwords,
        content_words_only=not args.all_pos,
        dedupe_exam_forms=not args.keep_even_form,
        custom_stopwords=load_exclude_words(args.exclude_file),
    )

    stats, meta = extract_word_frequencies(files, config)
    saved = save_results(stats, meta, args.output, prefix=args.prefix)

    print("=" * 60)
    print(f"분석 엔진     : {meta['engine']}")
    print(f"처리 파일 수  : {meta['files_processed']}개 ({', '.join(meta['file_names'])})")
    for detail in meta.get("file_details", []):
        if detail.get("skipped_pages", 0) > 0:
            print(
                f"  - {detail['file']}: 홀/짝 중복 {detail['skipped_pages']}페이지 자동 제외 "
                f"({detail['used_pages']}/{detail['total_pages']}페이지 사용)"
            )
    empty_files = meta.get("empty_files", [])
    if empty_files:
        print(
            f"[경고] 텍스트가 추출되지 않은 파일 {len(empty_files)}개 (스캔본 PDF 가능성): "
            f"{', '.join(empty_files)}"
        )
    print(f"추출 총 토큰  : {meta['total_tokens']:,}개")
    print(f"고유 단어 수  : {meta['unique_words']:,}개")
    print("=" * 60)

    if meta["engine"].startswith("basic"):
        print(
            "[팁] 더 정확한 원형 복원과 고유명사 제외를 위해 spaCy 설치를 권장합니다:\n"
            "     pip install -r requirements.txt\n"
            "     python -m spacy download en_core_web_sm\n"
        )

    preview_n = min(args.top, len(stats))
    print(f"[상위 {preview_n}개 빈출 단어]")
    print(f"{'순위':>4}  {'단어(원형)':<18} {'빈도':>5} {'파일수':>6}  {'품사':<5} {'지문 내 형태'}")
    print("-" * 60)
    for rank, item in enumerate(stats[:preview_n], start=1):
        forms_str = ", ".join(item.forms[:4])
        if len(item.forms) > 4:
            forms_str += ", ..."
        print(
            f"{rank:>4}  {item.word:<18} {item.count:>5} {item.doc_freq:>6}  "
            f"{item.pos:<5} {forms_str}"
        )

    print("\n[저장 완료]")
    for fmt, path in saved.items():
        print(f"  - {fmt.upper():<4}: {path}")


if __name__ == "__main__":
    main()
