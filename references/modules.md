# 선택 레이어

목적과 어투 외에 교정 강도, 표현 변화 범위, 문서 골격을 독립적으로 선택한다.

| 레이어 | 플래그 | 역할 | 자동 선택의 기본값 |
|---|---|---|---|
| 맞춤법 | `--grammar` | 고정 오탈자와 문맥형 문법 후보 | `standard` |
| 표현 | `--expression` | 번역 흔적과 군더더기 처리 범위 | 목적·내용 단서 우선, 단서가 없으면 `preserve` |
| 형식 | `--format` | 목적별 빈 초안의 구간 순서 | 목적 대응표 |

`auto`는 목적과 문장 단서를 함께 평가한다. 예를 들어 `column`·`digest`는 `tighten`에 가점을 준다.
목적 단서가 없는 문서는 `column`으로 분류되므로 표현도 `tighten`으로 선택될 수 있다. 실제 선택과
이유는 `contract.json`에서 확인한다. 원문의 말투와 길이를 우선하려면 `--expression preserve`를
명시한다. `tighten`·`humanize`의 `needs_edit` 표시는 검토 의무이며, 검토 후 `변경없음`을 선택할 수 있다.

```bash
python3 scripts/load_module.py --list
python3 scripts/load_module.py format auto --text-file notes.txt --purpose email
python3 scripts/run_copyedit.py notes.txt --new-run --mode draft --purpose email
```

## 맞춤법 팩

| id | 범위 |
|---|---|
| `standard` | 고정 오류를 교정하고 문맥형 항목을 제안 |
| `strict` | 띄어쓰기와 혼동 어휘까지 세밀하게 검토 |
| `light` | 인용·코드 비중이 높은 문서에서 자동 교정 최소화 |

## 표현 팩

| id | 범위 |
|---|---|
| `preserve` | 원문의 말투와 길이를 우선 |
| `tighten` | 의미가 겹치는 수식과 빈 표현을 축소 (조사·어미·필수 성분은 떼지 않는다) |
| `humanize` | 번역 흔적·상투적인 자동 생성 문구·전보문체(명사구 종결)를 문맥별 검토·복원 |

전보문체 복원의 기저 규칙은 [fluent-korean-rules.md](fluent-korean-rules.md)가 담당하며, 표현 팩
선택과 무관하게 모든 산문에 선행 적용된다. 주입용 축약본은 `avoidance-pack.generated.md`.

## 형식 팩

| id | 구간 순서 |
|---|---|
| `email-brief` | 목적 · 맥락 · 요청 · 기한·후속 조치 |
| `report-memo` | 결론 · 근거 · 필요한 결정 |
| `editorial-arc` | 쟁점 · 원인·책임 · 판단 · 기존 요구 |
| `column-arc` | 맥락 · 관점 · 근거 · 남은 쟁점 |
| `paper-note` | 범위 · 방법·근거 · 한계 · 함의 |
| `explainer-arc` | 정의 · 조건·비교 · 판단 기준 |
| `digest-cards` | 요지 · 근거·링크 · 의미 |
| `bok-issue-note-arc` | 발견 · 맥락 · 범위 · 동향 · 메커니즘 · 실증 · 이질성 · 한계 · 시사점 |

`--mode draft`가 구조와 빈 칸을 만들지만 사실 내용을 생성하지 않는다. `--format auto`는 명시적
목적에 대응하는 팩을 우선해야 한다.

새 레이어는 `layers.json`과 해당 팩 디렉터리에 선언한다. 단서는 공개적이고 일반적인 표현만 사용하며
실제 문서나 사람의 문장을 넣지 않는다.

## 제한 문자

문자 정규화는 교정 강도와 별개다. 전각 라틴과 일부 호환 문자는 정규화하고, 원문에 없던 제한 문자는
기본 설정에서 거부한다. 원문에 있던 표기와 줄임표는 유지한다.
