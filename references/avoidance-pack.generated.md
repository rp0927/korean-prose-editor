<!-- 자동 생성: generate_avoidance_pack.py · SSOT=style-pattern-registry.json (v2.0, 2026-07-16). 직접 편집 금지. -->
## 한국어 문체 회피 규칙

- **[HARD] ambiguous-bak-verb** — 한 동사로 여러 동작을 뭉뚱그린 표현 — 문맥에 맞는 구체 동사 권장. 틱을 인용해 금지하는 메타 참조(따옴표 안 사전형·나열형)를 제외하고 **사용 금지**. 올바른 대체: 명시 / 삽입 / 추가 / 기록 / 고정 / 각인 / 포함 / 기재 / 설정.
- **[SOFT] ambiguous-alignment-noun** — 부합·일치·일관성·호환을 한 말로 뭉뚱그린 표현. 대체: 부합 / 일치 / 따름 / 준수 / 호환 / 일관성 / 적합도.
- **[SOFT] visual-description-cliche** — 텍스트에 구현되지 않은 시각 디자인 설명이 남음 — 실제 디자인 속성으로 처리. 대체: 강조 / 구분선 적용 / 좌측 시각 계층.
- **[MONITOR]** stiff-resultative, arrow-bleed-prose, nominalization-doebnida — 가급적 회피(현재 비차단, 추적 중).

- 반복 효율보다 **정확성·명확성** 최우선. 한 단어가 여러 영어 개념을 덮는 번역 금지.
- 텍스트 안에 구현되지 않은 디자인 설명을 남기지 않는다. 실제 시각 산출물은 CSS나 디자인 시스템으로 구현한다.
- 상세 안내: `references/style-pattern-guide.md` · 레지스트리: `references/style-pattern-registry.json`
- 산출물 완료 전 `bash scripts/gate_korean_prose.sh <path>`를 실행한다.
