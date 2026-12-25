# 실행 프로세스

`scripts/run_copyedit.py`가 모든 실행 상태의 단일 진입점이다. 이 문서는 보존 윤문을 기준으로
파일 변화와 실패 조건을 설명한다.

## 상태 흐름

```text
입력 파일
  → prepare
  → remaining.json 검토
  → import 또는 stamp-clean
  → finish
  → final.md + 검증 보고
```

`deterministic`은 고정 규칙 적용, 미수정 표시, 마무리를 한 번에 수행하는 스모크 테스트용 모드다.
`--new-run`은 모드가 아니라 `prepare`, `deterministic`, `draft`에 붙이는 새 run 생성 플래그다.

## 1. run 만들기

```bash
python3 scripts/run_copyedit.py input.txt \
  --new-run --mode prepare --purpose auto --emit-prompt --runs-root ./local-runs
```

출력된 `run_dir`을 이후 명령의 `--outdir`에 전달한다. run에는 원문 사본이 들어가므로 공유 범위를
먼저 정한다.

`prepare`가 생성하는 주요 파일은 다음과 같다.

| 파일 | 내용 |
|---|---|
| `01_input.txt` | 입력 원문 사본 |
| `contract.json` | 목적과 선택한 레이어 |
| `segments.json` | 구조 구간과 편집 대상 문장 |
| `worksheet.md` | 문장별 원문, 수정문, 규칙 |
| `remaining.json` | 아직 판단이 필요한 항목 |
| `remaining-prompt.md` | `--emit-prompt` 사용 시 작성 안내와 분할 파일 목록 |
| `progress.json` | 단계와 미검토 개수 |
| `pipeline.json` | 원문 해시, 현재 단계, 마지막 종료 코드와 오류 |

## 2. 수정안 반영하기

`remaining-prompt.md`를 읽고 안내된 분할 파일, 또는 분할 파일이 없을 때 `remaining.json`에서
`needs_edit`가 참인 항목을 검토한다. `remaining.json`의 `batches`는 생성된 분할 파일 이름을
기록한다. 파일의 원래 `idx`를 유지하고 모두 처리했는지 확인한다. 결과는 JSON 또는 JSONL로 작성한다.
현재 목록의 모든 분할 파일을 먼저 검토하고 수정안을 한 파일에 모아 한 번에 import한다.
import 뒤에는 남은 문장을 기준으로 분할 파일 이름이 재배정된다. 추가 검토가 필요하면
`--mode remaining --emit-prompt`로 목록과 안내를 새로 만든 뒤 읽는다.

```json
[
  {"idx": 8, "yun": "검토 결과는 다음 회의에서 공유합니다.", "rule": "ST-1"},
  {"idx": 9, "rule": "변경없음"}
]
```

```bash
python3 scripts/run_copyedit.py --outdir <run_dir> --mode import --edits edits.json
python3 scripts/run_copyedit.py --outdir <run_dir> --mode stamp-clean
```

`yun` 하나에는 문장 하나만 둔다. `변경없음`은 읽고 유지했다는 기록이며 빈 칸과 다르다.

## 3. 마무리하기

```bash
python3 scripts/run_copyedit.py --outdir <run_dir> --mode finish
```

마무리 단계는 문장 수, 변경량, 제한 문자, 종결문체, 용어 표기, 플레이스홀더, 같은 대상의 반대
판단을 검사한다. 원문에 없던 빈칸 표기가 생기면 종료 코드 1이다. 왔다갔다 판단은
`integrity.json`에 경고로 남긴다. 실패하면 종료 코드와 `pipeline.json`의 `stage`, `exit_code`,
`error`를 확인하고 해당 항목만 다시 고친다. `status`는 이
상태를 보여 주며, `pipeline.json`에 이전 finish 위치가 기록된 경우 그 경로도 출력한다. 실패한 글자
감사 보고나 직전 finish 결과는 현재 결과와 혼동되지 않도록 `.previous-finish/attempt-*`로 이동할 수
있다.

```bash
python3 scripts/run_copyedit.py --outdir <run_dir> --mode status
```

## 전체 모드

| 모드 | 기능 |
|---|---|
| `prepare` | 분절, 힌트, 고정 교정, 미검토 목록 생성. `--emit-prompt`면 같은 목록으로 작성 안내도 생성 |
| `remaining` | 현재 워크시트에서 미검토 목록 재생성. `--emit-prompt`면 작성 안내 파일도 생성 |
| `import` | 외부 수정안 반영 |
| `stamp-clean` | 수정 불필요 항목을 검토 완료로 표시 |
| `finish` | 재조립과 검증, 요약 생성 |
| `deterministic` | 고정 교정부터 마무리까지 실행 |
| `status` | 현재 진행 상태 출력 |
| `summary` | 변경 목록과 요약 재생성 |
| `voice` | 어투 후보 보고 |
| `suggest` | 레이어 후보 보고 |
| `draft` | 형식 팩을 이용한 빈 초안 생성 |
| `import-slots` | 채운 초안 칸 반영 |

## 새 run 플래그

`--new-run`은 날짜 기반 run 디렉터리를 예약하고 입력을 `01_input.txt`로 복사한다. `prepare`,
`deterministic`, `draft`에서만 쓸 수 있으며 입력 파일이 필요하다. `--outdir`도 함께 지정했다면 대상
디렉터리는 비어 있어야 한다. 기존 run을 이어 갈 때는 `--new-run` 없이 정확한 `--outdir`을 넘긴다.

## 목적과 레이어

```bash
python3 scripts/load_purpose.py --help
python3 scripts/load_voice.py --list
python3 scripts/load_module.py --list
```

- `--purpose`: `editorial`, `column`, `explainer`, `paper`, `report`, `report-bok`, `email`, `digest`, `auto`
- `--voice`: 추상 수사 방식 또는 `auto`, `none`
- `--grammar`: `standard`, `strict`, `light`, `auto`
- `--expression`: `preserve`, `tighten`, `humanize`, `auto`
- `--format`: 목적별 구조 팩 또는 `auto`

`auto` 결과는 `contract.json`에 이유와 함께 기록된다. 자동 선택이 목적과 맞지 않으면 식별자를
명시해서 다시 준비한다.

## 종료 코드와 대응

| 코드 | 원인 | 대응 |
|---:|---|---|
| 0 | 단계 완료 | 산출물 확인 |
| 1 | 문체·용어 또는 원문 보존 검사 실패 | 보고된 문장과 토큰을 원문과 대조 |
| 2 | 잘못된 입력, 식별자, 수정안, 문장 수 | 오류 메시지와 입력 형식 확인 |
| 3 | 변경량 제한 초과 | 수정 범위를 줄이고 다시 실행 |
| 4 | 미검토 항목 존재 | 수정안 또는 `변경없음` 표시 추가 |
| 5 | 원문에 없던 제한 문자 | 문자 출처를 확인하고 수정 |

## 초안 모드

```bash
python3 scripts/run_copyedit.py notes.txt \
  --new-run --mode draft --purpose report --runs-root ./local-runs
python3 scripts/run_copyedit.py --outdir <run_dir> \
  --mode import-slots --edits filled-slots.json
```

초안의 빈 칸은 구조 안내일 뿐이다. 원문에 없는 사실, 수치, 요청, 사례를 자동으로 채우지 않는다.
`outline.md`와 `draft.md`는 생성 결과이므로 다음 입력처럼 직접 편집하지 않는다. 채울 내용은 생성된
`slots.json`을 복사한 JSON에서 각 `slots[]`의 `body`와 최상위 `leftover`에만 적고 `--edits`로
가져온다. `format`, 슬롯 `id`, `title`, `hint`와 배열 구조는 유지한다. `body`·`leftover`를 포함한
문자열 필드에 NUL이나 양방향 제어 문자 같은 숨은 제어 문자를 넣지 않는다.

## 실행 안전과 로컬 보관

### 동시 실행 잠금

상태를 바꾸는 명령은 run 루트에 `.run.lock`을 원자적으로 만든다. 잠금이 이미 있으면 다른 작업이
실행 중이거나 이전 프로세스가 비정상 종료된 것으로 보고 중단하며 자동 삭제하지 않는다. 잠금이
남았을 때는 다음 순서로 확인한다.

1. 오류 메시지의 run 경로와 `.run.lock` 안의 `pid`, `created_unix_ns`, `token`을 읽는다.
2. `ps -p <pid> -o pid=,command=`로 그 PID가 살아 있는지 확인한다. PID는 재사용될 수 있으므로
   프로세스 명령과 해당 run을 실제로 쓰는 작업인지도 함께 확인한다.
3. 편집기·에이전트·터미널 등 해당 run을 쓸 수 있는 다른 작업이 없고 프로세스도 끝났음을 확인한다.
4. run 경로를 다시 확인한 뒤 **그 run의 `.run.lock` 한 파일만** 수동으로 삭제한다. 상위 디렉터리나
   여러 run을 대상으로 재귀 삭제하지 않는다.

잠금 파일의 토큰이 실행 도중 바뀌었다면 다른 프로세스가 파일을 교체한 것일 수 있으므로 삭제하지
말고 run을 복사해 조사한다.

### 이전 finish와 실패 보고

`import`, `stamp-clean`, 새 `prepare`, 새 `draft`, 새 `finish`처럼 결과를 무효화하는 작업은 기존
`final.md`, `summary.md`, `changes.json`, `script_audit.json`을
`.previous-finish/attempt-<번호>/`로 옮긴다. `finish` 실패 시 현재 루트에는 성공 결과가 남지 않고,
`pipeline.json`에는 `stage: failed`, 종료 코드, 오류가 기록된다. 실패 직전 감사 보고가 필요하면
`status`의 `실패 산출물` 경로에 있는 `script_audit.json`을 확인한다. 직전 성공 결과는 별도의
`이전 finish` 경로에 남아 둘을 혼동하지 않는다. 실패가 감사 파일 생성 전 발생했다면
`실패 산출물` 경로는 표시되지 않을 수 있다.

이 보관 디렉터리에도 원문에서 파생된 문장과 검사 결과가 들어갈 수 있다. 필요한 결과를 검증한 뒤
정확한 단일 run의 특정 `attempt-*` 경로만 삭제한다. 자동 정리나 광범위한 재귀 삭제는 하지 않는다.
run 전체가 더 이상 필요 없다면 먼저 경로와 백업 필요 여부를 확인한 뒤 그 run 하나를 폐기한다.

### 요약 해석

`summary.md`와 `changes.json`은 변경 문장 수와 문자 변경 구간 비율을 기록한다. 변경률은 검토
신호이지 의미 보존의 증명이 아니다. 30% 초과 경고와 50% 초과 중단은 기본 가드이며, 최종 결과는
원문과 직접 대조한다.

## 운영 원칙

- 긴 문서는 `remaining-001.json` 같은 분할 파일로 처리한다.
- 입력 사본과 중간 파일은 로컬에 남는다. 민감 문서는 공개 저장소 밖에서 실행한다.
- `.previous-finish/`까지 민감한 로컬 산출물로 다룬다.
- 외부 공유 전 `summary.md`만 보지 말고 `final.md`와 원문을 직접 대조한다.
- 전체 회귀 검사는 `python3 -m unittest discover -s tests -p 'test*.py' -q`로 실행한다.
