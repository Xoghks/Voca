# TOEIC Clean-Room 데이터 출처 및 라이선스 가이드

이 폴더의 단어장 파이프라인은 **상업적(유료) 앱 정식 출시**를 전제로, 저작권이 명확히 허용된 오픈소스 학술 데이터셋과 BSD 라이선스 사전만 조합하여 구축되었습니다.

> **제외된 비허용/고위험 소스:**
> - `Oxford 5000 (oxford-5k.csv)` — Oxford University Press 저작권 보유로 상용 파이프라인에서 제외
> - 시중 출판사/학원 단어장 PDF 및 기존 `data/toeic.js` — 저작권 분쟁 예방을 위해 재사용 금지 (클린 룸 신규 생성)

---

## 1. 사용 데이터셋 및 라이선스

| 데이터셋 | 출처 / 저작자 | 라이선스 | 상업적 이용 | 필수 의무 |
|---|---|---|---|---|
| **NGSL 1.2** (2,809) | Browne, C., Culligan, B., & Phillips, J. (`newgeneralservicelist.com`) | **CC BY-SA 4.0** | 가능 | 저작자 표시(BY), 파생 단어 목록 동일조건(SA) |
| **TSL 1.2** (1,250) | Browne, C., & Culligan, B. (`newgeneralservicelist.com`) | **CC BY-SA 4.0** | 가능 | 저작자 표시(BY), 파생 단어 목록 동일조건(SA) |
| **BSL 1.2** (1,744) | Browne, C., & Culligan, B. (`newgeneralservicelist.com`) | **CC BY-SA 4.0** | 가능 | 저작자 표시(BY), 파생 단어 목록 동일조건(SA) |
| **CEFR-J Wordlist 1.5** | Yukio Tono, Tokyo University of Foreign Studies (Tono Lab) | **무료 연구·상업 이용 허용** | 가능 | 출처(인용) 표기 필수 |
| **Octanove Vocabulary Profile C1/C2 1.0** | Octanove Labs | **CC BY-SA 4.0** | 가능 | 저작자 표시(BY), 파생 레벨 데이터 동일조건(SA) |
| **CMU Pronouncing Dictionary (`eng_to_ipa`)** | Carnegie Mellon University | **BSD 2-Clause** | 가능 | 저작권 고지 유지 |

---

## 2. 앱 내 설정/정보 화면 표기 문구 (복사해 사용)

### 오픈소스 및 데이터 출처 (Sources & Licenses)
```text
• New General Service List (NGSL 1.2), TOEIC Service List (TSL 1.2), Business Service List (BSL 1.2)
  By Browne, C., Culligan, B., & Phillips, J. (https://www.newgeneralservicelist.com)
  Licensed under CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/)

• CEFR-J Wordlist Version 1.5
  Compiled by Yukio Tono, Tokyo University of Foreign Studies (Tono Laboratory)

• Octanove Vocabulary Profile C1/C2 Version 1.0
  By Octanove Labs, licensed under CC BY-SA 4.0

• Pronunciations (IPA) derived from the CMU Pronouncing Dictionary
  Copyright (C) 1993-2015 Carnegie Mellon University (BSD 2-Clause License)
```

### 상표권 면책 고지 (Trademark Disclaimer)
```text
TOEIC® is a registered trademark of Educational Testing Service (ETS).
This application is an independent study tool and is not affiliated with, endorsed, or approved by ETS.
(TOEIC®은 ETS의 등록상표이며, 본 앱은 ETS와 무관한 독립 학습 도구입니다.)
```
