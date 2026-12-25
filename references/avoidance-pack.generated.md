<!-- 자동 생성: generate_avoidance_pack.py · SSOT=style-pattern-registry.json (v2.1, 2026-08-20). 직접 편집 금지. -->
## 한국어 문체 회피 규칙

- **[HARD] ambiguous-bak-verb** — 한 동사로 여러 동작을 뭉뚱그린 표현 — 문맥에 맞는 구체 동사 권장. 패턴을 인용해 금지하는 메타 참조(따옴표 안 사전형·나열형)를 제외하고 **사용 금지**. 올바른 대체: 명시 / 삽입 / 추가 / 기록 / 고정 / 각인 / 포함 / 기재 / 설정.
- **[SOFT] ambiguous-alignment-noun** — 부합·일치·일관성·호환을 한 말로 뭉뚱그린 표현. 대체: 부합 / 일치 / 따름 / 준수 / 호환 / 일관성 / 적합도.
- **[SOFT] visual-description-cliche** — 텍스트에 구현되지 않은 시각 디자인 설명이 남음 — 실제 디자인 속성으로 처리. 대체: 강조 / 구분선 적용 / 좌측 시각 계층.
- **[SOFT] connective-ending** — 연결어미로 문장이 끝남 — 서술어와 종결어미로 완결 (fluent-korean F-2). 대체: 맥락에 맞는 표현.
- **[MONITOR]** stiff-resultative, arrow-bleed-prose, nominalization-doebnida, nounphrase-ending, genitive-chain, emdash-cluster — 가급적 회피(현재 비차단, 추적 중).

- 반복 효율보다 **정확성·명확성** 최우선. 한 단어가 여러 영어 개념을 덮는 번역 금지.
- 텍스트 안에 구현되지 않은 디자인 설명을 남기지 않는다. 실제 시각 산출물은 CSS나 디자인 시스템으로 구현한다.
- 상세 안내: `references/style-pattern-guide.md` · 레지스트리: `references/style-pattern-registry.json`
- 산출물 완료 전 `bash scripts/gate_korean_prose.sh <path>`를 실행한다.

<!-- 정적 파셜: generate_avoidance_pack.py가 avoidance-pack.generated.md 말미에 병합한다.
     SSOT는 references/fluent-korean-rules.md — 조항 변경 시 두 파일을 함께 갱신한다. -->
## 한국어 형태·통사 복원 규칙 (전보문체 방지)

- 조사와 어미를 생략하지 않는다. 'concise'는 형태소를 떼라는 뜻이 아니다 — 겹치는 수식과 재진술을 줄여서 압축한다.
- 산문 문장은 서술어와 종결어미로 완결한다. 명사구·연결어미 종결 금지 (헤더·목록·표는 예외).
  [설정 변경 후 재시작 필요. → 설정을 변경한 뒤에는 재시작해야 합니다.]
- 의미 있는 문장 성분을 생략하지 않는다. '의' 연쇄는 성분 생략의 신호다.
  [사본의 문구는 작업의 상황을 → 사본에 기재된 문구는 작업이 진행되는 상황을]
- 한자어는 배격하지 말고 맥락에 맞게 고른 뒤 조사·어미로 관계를 명시한다. 비유적 어휘로 일반 명사·동사를 대체하지 않는다.
- 엠대시(—)는 콜론·접속사·문장 분리로 풀고, 범위는 en dash(–)를 쓴다.
- 직접 인용·코드·코드 주석에는 적용하지 않는다. 상세: `references/fluent-korean-rules.md`
