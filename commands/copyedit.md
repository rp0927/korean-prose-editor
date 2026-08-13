---
description: 한국어 산문 파일을 문장 단위로 준비·검토·재조립하는 korean-prose-editor 워크플로.
argument-hint: "[UTF-8 파일경로] [목적: editorial|column|explainer|paper|report|email|digest|auto]"
---

# /copyedit — 한국어 산문 첨삭·윤문

설치된 `korean-prose-editor` 스킬의 `SKILL.md`를 처음부터 읽고 그 절차만 따른다. 스크립트는
`$SKILL/scripts/run_copyedit.py`만 호출한다.

## 적용 대상

- **적합**: 산문 위주 한국어 문서 — 리서치 다이제스트, 뉴스레터 본문, 문서 초안, 회고,
  이메일 초안, 보고서 서술 단락.
- **구조 보호**: Markdown 헤딩, 목록 항목, 블록 인용, 표, 구분선, 펜스 코드와 들여쓴 코드 블록은
  `structure` 레코드로 분리하며 바이트 단위로 유지한다.
- **내용 보호**: 산문 안의 직접 인용, 인라인 코드, 수식은 그 내용과 개수·순서를 유지한다. 같은
  문장 안의 주변 산문은 편집 대상이다.

## 사용법

```
/copyedit <UTF-8 파일경로> [purpose]
```

붙여넣은 본문은 임시 UTF-8 파일로 저장한 뒤 그 경로를 넘긴다. 공개 CLI는 파일 입력만 받는다.

## 실행

입력: `$ARGUMENTS`

위 입력에 대해 **korean-prose-editor**를 실행한다. `PROCESS.md`를 따르고, 다음 가드를 지킨다.

- 먼저 `$SKILL/scripts/run_copyedit.py INPUT --new-run --mode prepare --purpose auto`로 run을 만들고
  `--mode remaining --emit-prompt`로 작성 안내를 만든다. 사용자가 목적을 지정했다면 그 목적의
  형식이 본문 단서보다 우선한다. 초안 골격은 `--mode draft`를 사용한다. 어투를 끄려면
  `--voice none`을 쓴다. 목록은 `python3 $SKILL/scripts/load_module.py --list`로 본다.
- `remaining.json`의 미검토 문장만 읽고 edits JSON을 `--mode import`로 반영한다. 워크시트 칸을
  직접 고치지 않는다. `integrity`의 플레이스홀더와 왔다갔다 판단을 우선 본다.
- 윤문과 규칙이 모두 비면 미검토 상태이며, 재조립은 종료 코드 4로 끝난다. 빈 칸으로 마치지 않는다.
- 문장 수가 원본과 다르면 종료 코드 2로 실패한다.
- 변경률 30% 초과는 경고, 50% 초과는 종료 코드 3으로 중단한다. 원문 수치·URL·식별자·직접 인용·
  인라인 코드·수식이 손상돼도 중단한다.
- 원문에 없던 제한 문자는 기본 설정에서 거부한다. `--allow-script`는 입력 언어를 확인하고 그 변경을
  명시적으로 허용할 때만 사용한다.

완료 후 `final.md` 경로와 `summary.md`의 변경 문장 수·변경률을 보고한다. `pipeline.json`이
`stage: finish`, `exit_code: 0`인지 함께 확인한다. 워크시트 전문과 `.previous-finish/` 내용은 채팅에
붙이지 않는다.
