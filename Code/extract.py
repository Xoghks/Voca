import csv
import os
import re
from pypdf import PdfReader

# 1. PDF 파일 경로 설정 (실제 파일 위치에 맞게 수정하세요)
pdf_path = r"C:\Test\Code\토익-단어장-PDF-for-PC-A4size-All.pdf"

reader = PdfReader(pdf_path)
full_text = ""

for page in reader.pages:
  text = page.extract_text()
  # 하단 광고 문구("단어 Save 와 단어 Quiz") 제거
  text = re.sub(r"단어\s*Save\s*와\s*단어\s*Quiz", "", text)
  full_text += "\n" + text

# 2. 번호(1~2109)와 영단어 매칭 추출
# PDF 구조상 '번호 -> 영단어 -> 같은 번호' 패턴으로 반복됨
pattern = re.compile(
    r"(?<!\d)(\d{1,4})\s+([a-zA-Z][a-zA-Z\s-]*?)(?=\s+\1(?!\d))"
)

extracted = {}
for match in pattern.finditer(full_text):
  num = int(match.group(1))
  # 줄바꿈으로 쪼개진 단어(예: accommodation\nS -> accommodations) 병합 및 공백 정리
  word = re.sub(r"\s+", "", match.group(2))

  if 1 <= num <= 2109 and num not in extracted:
    extracted[num] = word

# 3. 번호순 정렬 및 결과 확인
sorted_words = [extracted[i] for i in sorted(extracted.keys())]
print(f"추출된 총 단어 수: {len(sorted_words)} / 2109개")

# 누락된 번호가 있는지 검증
missing = set(range(1, 2110)) - set(extracted.keys())
if missing:
  print(f"누락된 번호: {sorted(missing)}")

# 4. TXT 파일 저장 (단어만 한 줄씩)
base_dir = os.path.dirname(pdf_path)
txt_path = os.path.join(base_dir, "toeic_words.txt")
with open(txt_path, "w", encoding="utf-8") as f:
  f.write("\n".join(sorted_words))

# 5. CSV 파일 저장 (번호, 단어)
csv_path = os.path.join(base_dir, "toeic_words.csv")
with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
  writer = csv.writer(f)
  writer.writerow(["No", "Word"])
  for num in sorted(extracted.keys()):
    writer.writerow([num, extracted[num]])

print(f"저장 완료:\n- {txt_path}\n- {csv_path}")