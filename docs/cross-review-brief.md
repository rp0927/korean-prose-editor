# 독립 교차 검토 브리프

이 문서는 새로운 세션의 검토자가 공개 배포 후보를 재현하고 판정하는 절차다. 작성자가 남긴 완료
주장을 전제로 삼지 말고 코드, 문서, 테스트 결과를 직접 확인한다.

## 1. 검토 범위

- `scripts/`: 분절, 수정안 반영, 재조립, 보존 검사, CLI 상태 전환
- `references/`: 공개 규칙, 목적·어투·레이어 팩
- `tests/`: 단위·통합·실패 경로
- `README.md`, `PROCESS.md`, `SKILL.md`: 사용자 계약
- `LICENSE`, `NOTICE`, `SECURITY.md`, `CONTRIBUTING.md`: 공개 운영 문서
- `.github/workflows/ci.yml`: 지원 Python 버전의 자동 검사

특정 워크스페이스의 상위 게이트나 비공개 데이터는 검토 전제가 아니다. 저장소 하나만 내려받은
상태에서 핵심 검사를 실행할 수 있어야 한다.

## 2. 핵심 계약

1. 보존 윤문은 편집 대상 문장 수와 순서를 유지한다.
2. 검토 표시가 없는 문장은 성공으로 처리하지 않는다.
3. 사실, 수치, 이름, 인용, URL, 확신 수준은 결과에서 유지된다.
4. 자동 패턴은 후보를 표시할 뿐 문맥 판단을 대신하지 않는다.
5. 원문에 없던 제한 문자는 기본 설정에서 거부한다.
6. 목적과 어투는 사람이나 매체가 아닌 추상 기능으로 표현한다.
7. 실행 원문과 중간 파일은 로컬 run에만 남는다.

## 3. 읽을 순서

1. `README.md`와 `PROCESS.md`
2. `SKILL.md`와 `references/prime-directives.md`
3. `scripts/run_copyedit.py`
4. `scripts/segment.py`, `scan.py`, `fill_worksheet.py`, `remaining.py`
5. `scripts/reassemble.py`, `script_guard.py`, `verify_consistency.py`
6. 목적·어투·레이어 로더와 팩
7. 테스트와 CI

## 4. 자동 검증

저장소 루트에서 실행한다.

```bash
python3 --version
python3 -m compileall -q scripts tests
python3 scripts/validate_release.py --json
python3 -m unittest discover -s tests -p 'test*.py' -q

python3 - <<'PY'
import json
from pathlib import Path
for path in Path("references").rglob("*.json"):
    json.loads(path.read_text(encoding="utf-8"))
print("JSON OK")
PY
```

테스트 개수는 고정된 수용 기준이 아니다. 실제 실행 개수, 실패·오류·건너뜀 수, Python 버전을
검토 기록에 남긴다.

## 5. 수동 재현

임시 디렉터리를 사용한다.

```bash
python3 scripts/load_voice.py --list
python3 scripts/load_module.py --list
python3 scripts/script_guard.py --text '회의 자료는 ＡＰＩ 문서를 참고한다。'
python3 scripts/run_copyedit.py tests/sample_in.txt \
  --new-run --mode deterministic --purpose column --runs-root /tmp/kpe-review
```

확인할 내용:

- `final.md`, `summary.md`, `changes.json`, `script_audit.json`이 생성되는가
- 전각 라틴과 문장부호가 예상대로 정규화되는가
- 원문 수치와 고유명사가 유지되는가
- Markdown 헤딩·목록·블록 인용·표·코드 블록이 바이트 단위로 유지되는가
- 산문 안 직접 인용·인라인 코드·수식은 내용과 개수·순서가 유지되면서 주변 산문은 편집되는가
- `contract.json`의 목적과 형식 팩이 일치하는가
- `summary.md`와 `changes.json`에 변경 문장 수와 변경률이 같은 값으로 기록되는가

## 6. 실패 경로

- 빈 윤문·빈 규칙이 남은 워크시트: 종료 코드 4
- 문장 수가 달라진 결과: 종료 코드 2
- 변경량 제한 초과: 종료 코드 3
- 원문에 없던 제한 문자: 종료 코드 5
- 잘못된 목적·어투·레이어 식별자: 종료 코드 2
- 문체·용어 또는 원문 보존 검사 실패: 종료 코드 1
- 두 문장으로 된 단일 `yun`: import 거부
- NUL·양방향 제어 문자·숨은 줄 구분자가 든 edits/slots: import 거부
- 실행 중인 run의 `.run.lock`: 두 번째 변경 명령 거부

실패 뒤에도 이전 성공 결과처럼 보이는 `final.md`가 현재 run 루트에 남지 않는지 확인한다.
`pipeline.json`의 `stage`, `exit_code`, `error`와 `status` 출력을 대조하고, 실패 감사 보고와 직전 성공
결과가 `.previous-finish/attempt-*`에 분리되어 있는지 확인한다. run이 사용 중일 때는 잠금을 지우지
않는다. stale 잠금 복구는 [PROCESS.md](../PROCESS.md#동시-실행-잠금)의 PID·명령·run 경로 확인 절차를
그대로 재현한다.

## 7. 독립 구현·겹침 검사

출처 고지의 주장은 작성 세션의 설명으로만 취급한다. 원본 저장소의 현재 HEAD와 도달 가능한 전체
Git 이력에 있는 모든 blob을 새로 받아 공개 후보와 비교한다. 얕은 clone은 과거 blob을 놓치므로 쓰지
않는다.

```bash
review_tmp="$(mktemp -d)"
git clone https://github.com/Turtle-Hwan/im-ai-copyeditor.git \
  "$review_tmp/im-ai-copyeditor"
git -C "$review_tmp/im-ai-copyeditor" rev-parse HEAD
git -C "$review_tmp/im-ai-copyeditor" rev-list --objects --all > "$review_tmp/all-objects.txt"
git -C "$review_tmp/im-ai-copyeditor" rev-list --all --count
cut -d' ' -f1 "$review_tmp/all-objects.txt" |
  git -C "$review_tmp/im-ai-copyeditor" cat-file --batch-check='%(objecttype)' |
  sort | uniq -c
```

비교 도구는 최소한 다음 두 검사를 수행해야 한다. 도구 이름과 버전 또는 검사 스크립트의 SHA-256,
원본 HEAD, 조사한 commit·blob 수를 결과에 남긴다.

1. **파일 바이트 검사**: 공개 후보의 모든 regular file을 원본 전체 이력의 모든 blob과 SHA-256 및
   바이트로 비교한다. 현재 HEAD의 blob 집합은 별도로 표시한다.
2. **의미 있는 블록 검사**: UTF-8 코드·규칙·문서·예문·테스트에서 줄 끝 공백과 빈 줄만 제외한 뒤
   연속된 비어 있지 않은 8줄 이상이 같은 블록을 찾는다. 현재 HEAD와 과거 blob을 구분해 경로,
   object id, 시작 줄을 기록한다. 줄 순서 변경이나 파일명 변경으로 검사를 피하지 않도록 전체 이력
   blob을 기준으로 한다.

판정 기준은 다음과 같다.

- 이 프로젝트가 채택한 표준 MIT `LICENSE` 본문 전체가 같은 것은 허용하며 결과에 예외로 적는다.
- 짧은 Python import, `if __name__ == "__main__"`, 일반적인 테스트 경로 설정처럼 8줄 미만의
  관용구는 자동 실패로 보지 않는다. 다만 기술적 판단이나 고유 문구가 같다면 길이와 무관하게 수동
  검토한다.
- `LICENSE` 이외의 정확히 같은 파일, 또는 코드·규칙·예문·테스트의 의미 있는 8줄 이상 같은 블록이
  하나라도 있으면 공개를 보류한다. 출처만 덧붙여 통과시키지 말고 해당 부분을 독립적으로 다시
  설계·구현·작성한 뒤 전체 검사를 반복한다.
- README와 NOTICE의 의도적인 프로젝트명·링크 언급은 출처 고지이므로 구현 겹침으로 분류하지 않는다.
  그 밖의 문서 블록은 수동으로 성격을 확인한다.
- 비교 결과 0건은 기술적 출처 감사의 증거일 뿐 저작권에 관한 법률 의견으로 확대하지 않는다.

작성 세션은 현재본과 전체 이력 비교에서 `LICENSE` 예외 밖의 정확히 같은 파일 및 의미 있는 블록이
0건이라고 보고했지만, 독립 검토자는 이 수치를 인용하지 말고 위 절차로 다시 산출한다.

## 8. 공개 배포 점검

```bash
rg -n 'BEGIN (RSA|OPENSSH|EC) PRIVATE KEY|api[_-]?key|token' . \
  --glob '!_workspace/**' --glob '!local-runs/**'
git status --short
git ls-files '_workspace/**' 'local-runs/**' '_archives/**' \
  '.previous-finish/**' '.run.lock' 'release-artifacts/**'
```

추가 확인:

- 실제 원문, 개인 경로, 비밀값, 내부 서비스 이름이 추적 파일에 없는가
- `.previous-finish/**`, `.run.lock`, `release-artifacts/**`가 추적되거나 압축에 섞이지 않았는가
- README의 설치·종료 코드·지원 버전이 코드와 같은가
- LICENSE와 NOTICE가 프로젝트의 현재 출처 기록을 정확히 설명하는가
- CI가 선택형 로컬 도구의 부재 때문에 실패하지 않는가
- 깨끗한 체크아웃에서 네트워크 연결 없이 기본 테스트가 도는가
- `release-files.txt`로 만든 압축 파일을 푼 뒤에도 공개 검사와 테스트가 도는가
- 이 디렉터리가 별도 저장소 루트에 있고 실제 GitHub Actions 실행이 성공했는가

## 9. 판정 기준

| 등급 | 뜻 |
|---|---|
| P0 | 데이터 손상, 비밀 노출, 보존 계약 파괴, 정상 실행 불가 |
| P1 | 잘못된 성공, 목적·형식 충돌, 실패 코드 누락 |
| P2 | 문서와 동작 차이, 이식성·접근성 문제 |
| P3 | 품질·유지보수 개선 제안 |

P0 또는 P1이 하나라도 있으면 공개 보류로 판정한다. 수정 후 전체 명령과 해당 재현 테스트를 다시
실행한다.

## 10. 결과 형식

```text
검토 환경: OS / Python / 커밋
자동 테스트: 실행 수 / 실패 / 오류 / 건너뜀
수동 재현: 명령별 종료 코드와 산출물
P0:
P1:
P2:
P3:
출처·개인정보 점검:
원본 비교: upstream HEAD / commit·blob 수 / 도구·스크립트 SHA-256 / 정확 파일 / 8줄 블록 / 허용 예외
결론: 공개 가능 | 수정 후 재검토
```
