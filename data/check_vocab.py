import re
import shutil
from pathlib import Path


def deduplicate_and_reindex_js(filename):
    base_dir = Path(__file__).resolve().parent
    file_path = base_dir / filename

    if not file_path.exists():
        print(f"❌ 파일을 찾을 수 없습니다: {file_path}")
        return

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    # words: [ ... ] 배열 내부 영역 찾기
    words_match = re.search(
        r"(words\s*:\s*\[)(.*?)(\n\s*\])", content, flags=re.DOTALL
    )
    if not words_match:
        print(
            "❌ JS 파일에서 'words: [ ... ]' 구조를 찾을 수 없습니다. 파일 형식을 확인해주세요."
        )
        return

    prefix = content[: words_match.start(2)]
    words_body = words_match.group(2)
    suffix = content[words_match.end(2) :]

    # 개별 단어 객체 블록({ id: ..., exampleKo: "..." }) 추출
    # 문자열 내부에 중괄호({, })가 있을 경우를 대비해 id와 exampleKo 경계 기준으로 안전하게 파싱
    object_pattern = re.compile(
        r'(\s*\{\s*id\s*:\s*\d+.*?exampleKo\s*:\s*(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')\s*,?\s*\})',
        flags=re.DOTALL,
    )
    raw_objects = object_pattern.findall(words_body)

    if not raw_objects:
        print("❌ 단어 객체를 추출하지 못했습니다. 키 순서를 확인해주세요.")
        return

    seen_words = set()
    cleaned_objects = []
    removed_info = []

    for obj_str in raw_objects:
        # 현재 객체의 id와 word 추출
        id_match = re.search(r"\bid\s*:\s*(\d+)", obj_str)
        word_match = re.search(
            r'\bword\s*:\s*(["\'])((?:\\.|(?!\1).)*)\1', obj_str
        )

        if not id_match or not word_match:
            continue

        orig_id = int(id_match.group(1))
        word_val = word_match.group(2).strip()
        word_lower = word_val.lower()

        # 대소문자 무시 기준으로 이미 등장한 단어면 제거 (id가 작은 앞선 항목 유지)
        if word_lower in seen_words:
            removed_info.append((orig_id, word_val))
            continue

        seen_words.add(word_lower)

        # 살아남은 객체는 새 id(1부터 n까지)로 교체
        new_id = len(cleaned_objects) + 1
        updated_obj = re.sub(
            r"(\bid\s*:\s*)\d+",
            rf"\g<1>{new_id}",
            obj_str,
            count=1,
        )
        cleaned_objects.append(updated_obj)

    # 결과 요약 출력
    print(f"=== 파일 정리 결과: {file_path.name} ===")
    print(f"원본 단어 수: {len(raw_objects)}개")
    print(f"제거된 중복 수: {len(removed_info)}개")
    print(f"최종 남은 단어 수: {len(cleaned_objects)}개 (ID: 1 ~ {len(cleaned_objects)})")

    if removed_info:
        print("\n[제거된 중복 항목 목록]")
        for r_id, r_word in removed_info:
            print(f"  - 기존 id:{r_id} ('{r_word}') 삭제됨")
    else:
        print("\n✅ 제거할 중복 단어가 없습니다. ID 연속성만 재정렬되었습니다.")

    # 백업 생성 후 원본 파일 덮어쓰기
    backup_path = file_path.with_suffix(file_path.suffix + ".bak")
    shutil.copy2(file_path, backup_path)

    # 객체들을 쉼표(,)로 연결해 재조립
    stripped_objects = [obj.rstrip().rstrip(",") for obj in cleaned_objects]
    new_words_body = ",".join(stripped_objects) + ","

    new_content = prefix + new_words_body + suffix
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    print(f"\n💾 저장 완료: {file_path}")
    print(f"🛡️ 원본 백업: {backup_path}")


if __name__ == "__main__":
    # 수정할 파일명 입력
    deduplicate_and_reindex_js("verbs.js")