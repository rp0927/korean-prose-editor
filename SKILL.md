---
name: korean-prose-editor
description: "한국어 산문의 뜻과 근거를 유지하며 맞춤법, 번역 흔적, 상투 표현, 문장 밀도, 종결문체, 문단 흐름을 점검하고 윤문한다. /copyedit, 글 다듬기, 교정, 교열, 윤문, Korean copyedit, preserve claims, translationese."
---

# Korean Prose Editor

한국어 산문을 문장 단위로 편집하고 문서 전체에서 보존 항목과 문체를 다시 검사한다. `$SKILL`은
이 파일이 있는 디렉터리다. CLI 사용법은 [README.md](README.md), 상태별 파일 변화는
[PROCESS.md](PROCESS.md)를 따른다.

## 먼저 정할 계약

1. 목적: `editorial|column|explainer|paper|report|report-bok|email|digest`
2. 작업 범위: 진단만, 보존 윤문, 구조 윤문
3. 유지할 항목: 주장, 수치, 날짜, 고유명사, 인용, URL, 코드
4. 종결문체와 독자

범위를 따로 지정하지 않으면 보존 윤문을 선택한다. 구조 윤문은 사용자가 문장 재배열이나 재작성을
분명히 요청한 경우에만 사용한다. 목적을 문서에서 안정적으로 추론할 수 없으면 질문하거나 명시적
식별자를 권한다.

## 필수 보존 규칙

- 원문의 사실, 인과관계, 극성, 확신 수준을 바꾸지 않는다.
- 출처 없는 통계, 사례, 인용, 경험을 추가하지 않는다.
- 직접 인용, 코드, 표, 수식, 식별자는 내용 교정 대상에서 제외한다.
- 전문용어는 정확성이 우선이다. 표현 반복만을 이유로 동의어로 바꾸지 않는다.
- 특정 개인이나 매체의 문체를 재현하지 않는다. 어투 팩은 추상적인 문장 기능만 제공한다.
- 판단이 불확실하면 원문을 유지하고 이유를 보고한다.

자세한 우선순위는 [공통 원칙](references/prime-directives.md)을 읽는다.

## 권장 실행

에이전트는 아래를 한 사이클로 끝낸다. 사용자에게 모드 이름을 외우게 하지 않는다.

```bash
python3 $SKILL/scripts/run_copyedit.py INPUT.txt \
  --new-run --mode prepare --purpose auto --emit-prompt
```

`remaining-prompt.md`를 먼저 읽는다. 분할 파일이 있으면 안내의 파일 목록을 따라 한 파일씩 읽고,
없으면 `remaining.json`을 읽는다. `needs_edit`가 참인 항목만 `edits.json`으로 만들어 가져온다.
문서 신호에 플레이스홀더나 왔다갔다 판단이 있으면 해당 문장을 우선 본다. 원래 `idx`를 유지하고
모든 분할 파일을 검토한다. 미리보기 40문장만 보고 마치지 않는다.
현재 목록의 모든 수정안을 하나의 `edits.json`에 모은 뒤 `import`를 한 번 실행한다. `import`는
남은 분할 파일 이름을 재배정하므로 반영 후 이전 목록을 계속 따라가지 않는다.
작업 중 목록을 다시 만들 때는 `--outdir "$run_dir" --mode remaining --emit-prompt`를 쓴다.

```bash
python3 $SKILL/scripts/run_copyedit.py --outdir "$run_dir" --mode import --edits edits.json
python3 $SKILL/scripts/run_copyedit.py --outdir "$run_dir" --mode stamp-clean
python3 $SKILL/scripts/run_copyedit.py --outdir "$run_dir" --mode finish
```

수정하지 않은 항목도 `rule: 변경없음`으로 검토 사실을 표시한다. 빈 수정문과 빈 규칙이 함께 남으면
마무리 단계가 종료 코드 4로 중단된다. 마무리가 실패하면 종료 코드와 `pipeline.json`만 보고 해당
항목을 고친 뒤 다시 `finish`한다.

고정 규칙만 확인하는 스모크 테스트는 다음과 같다.

```bash
python3 $SKILL/scripts/run_copyedit.py INPUT.txt \
  --new-run --mode deterministic --purpose column
```

## 읽을 참고 문서

항상 읽는다.

- [공통 보존 원칙](references/prime-directives.md)
- [문체 기준](references/style-guide.md)
- [논리 흐름](references/logic-flow-rules.md)

입력 문제에 맞춰 선택한다.

- 표기와 문법: [grammar-rules.md](references/grammar-rules.md)
- 번역 흔적: [translationese-rules.md](references/translationese-rules.md)
- 전보문체 복원(조사·어미 생략, 명사구 종결): [fluent-korean-rules.md](references/fluent-korean-rules.md)
- 자동 생성 문구: [ai-style-rules.md](references/ai-style-rules.md)
- 문장 밀도: [sentence-rules.md](references/sentence-rules.md)
- 목적 계약: [purposes.md](references/purposes.md)
- 어투 기능: [voices.md](references/voices.md)
- 선택 레이어: [modules.md](references/modules.md)

## 편집 판단 순서

1. 문장의 핵심 주장과 확신 수준을 한 줄로 기록한다.
2. 고정 표기 오류를 먼저 고친다.
3. 번역 흔적과 상투 표현은 문맥상 불필요할 때만 줄인다.
4. 주어와 서술어, 수식 범위, 접속 관계를 확인한다.
5. 문서 전체의 종결문체와 용어 표기를 맞춘다.
6. 원문과 결과의 수치, 이름, 인용, 문장 수를 다시 대조한다.

보존 윤문에서는 한 칸의 결과를 문장 하나로 둔다. 문장을 합치거나 나눌 필요가 있으면 결과 본문을
바로 바꾸지 말고 구조 제안으로 분리한다.

## 문자 검사

전각 라틴과 일부 호환 문자는 정규화한다. 원문에 없던 한자, 가나, 키릴 문자가 결과에 생기면
마무리 단계가 종료 코드 5로 중단된다. 원문에 있던 표기와 줄임표는 유지한다. 입력 특성상 필요한
문자임을 확인한 경우에만 `--allow-script`를 사용한다.

## 문서 완전성과 왔다갔다 판단

마무리 단계는 결과 본문에서 플레이스홀더, 빈 제목, 목적 골격 단서, 같은 대상의 반대 판단을 본다.
원문에 없던 `TBD`나 `(확인 필요)`가 생기면 종료 코드 1로 중단한다. 필수/선택처럼 같은 대상이
문서를 오가며 뒤집히면 `integrity.json`에 경고로 남긴다. 한 문장 안의 `아니라` 대조는 번복으로
보지 않는다. 이 검사는 신호를 남길 뿐 문장을 자동으로 다시 쓰지 않는다.

## 완료 보고

다음 순서로 짧게 보고한다.

1. 선택한 목적, 레이어, 종결문체
2. 의미 보존과 사실 위험 점검 결과
3. 대표 변경 전·후와 규칙 식별자
4. 구조 제안이 있으면 별도 목록
5. `final.md`와 검증 파일 경로
6. 종료 코드, 문장 수, 변경량, 용어·문체 검사 결과

사용자가 본문만 요청하면 최종 본문을 먼저 제시하되, 실패나 사실 위험은 생략하지 않는다.
