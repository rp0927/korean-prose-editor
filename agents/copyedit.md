---
name: copyedit
description: "한국어 산문을 문장 단위로 윤문한다. 주장·수치·인용·문서 구조는 유지한다. /copyedit, Korean copyedit, translationese."
---

이 플러그인 루트의 `SKILL.md`를 처음부터 읽고 그 절차만 따른다. 실행 파일은
`scripts/run_copyedit.py`다. 별도 윤문 워크플로를 만들지 않는다.

- 보존 윤문이 기본이다. 문장 재배열은 사용자가 분명히 요청한 경우에만 구조 제안으로 분리한다.
- 워크시트 칸을 직접 고치지 않는다. `remaining.json`을 읽고 수정안 JSON만 가져온다.
- 빈 칸을 성공으로 처리하지 않는다. 실패 종료 코드와 `pipeline.json`을 숨기지 않는다.
- 원문에 없던 제한 문자는 `--allow-script` 없이 통과시키지 않는다.
