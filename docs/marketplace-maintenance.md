# 공식 카탈로그 유지보수

이 저장소는 플러그인 소스이고, [공식 PR #238](https://github.com/xai-org/plugin-marketplace/pull/238)은
설치할 커밋과 구성 요소를 등록한다. 공식 등록 완료는 PR 병합과 설치 결과로 확인한다.

## 소스와 카탈로그를 연결하는 순서

1. 공개 소스의 기준 커밋에서 수정 브랜치를 만든다. 로컬에만 있는 후속 커밋은 별도 변경으로
   검토하고, 카탈로그 오류 알림만을 이유로 함께 발행하지 않는다.
2. `.grok-plugin/plugin.json`의 버전을 갱신한다. 기존 공개 태그는 이동하지 않는다.
3. 소스와 압축을 각각 검증한다.

   ```bash
   python3 -m compileall -q scripts tests
   python3 scripts/validate_release.py --json
   python3 -m unittest discover -s tests -p 'test*.py' -q
   bash scripts/archive_learning_data.sh
   grok plugin validate .
   ```

   압축을 풀었을 때 `.grok-plugin/plugin.json`, `SKILL.md`, `commands/copyedit.md`,
   `agents/copyedit.md`가 모두 있어야 한다. `release-files.txt`가 배포 대상을 정한다.
4. 리뷰한 소스 커밋의 공개 반영 승인을 받은 뒤 발행한다. GitHub에서 같은 40자리 커밋 SHA를
   다시 조회하고 소스 CI 결과를 확인한다. 로컬 커밋만으로 원격 인덱스 생성을 통과했다고 보고하지 않는다.
5. 카탈로그 수정 브랜치에 최신 `upstream/main`을 병합한다. 기존 `korean-prose-editor` 엔트리의
   `source.sha`만 새 공개 커밋으로 바꾸고, 인덱스는 공식 생성기로 다시 만든다.

   ```bash
   python3 scripts/validate-catalog.py
   python3 scripts/generate-plugin-index.py
   python3 scripts/generate-plugin-index.py --check
   ```

   카탈로그 CI는 Python 3.11을 사용한다. 워크플로의 Python 버전이 바뀌면 같은 버전으로 확인한다.
   PR 차이를 `upstream/main`과 비교해 대상 플러그인 밖의 변경이 섞였는지 확인한다.
6. 카탈로그 커밋의 공개 반영 승인을 받은 뒤 기존 PR 브랜치를 갱신한다. PR 본문에 적힌 소스
   SHA·버전·구성 요소도 실제 인덱스와 맞춘다. 중복 PR은 만들지 않는다.
7. PR의 최신 `headRefOid`, Actions의 `headSha`, 검증 job의 성공 여부를 함께 조회한다.
   다른 SHA에서 통과한 결과나 보안 검사 성공만으로 `Validate catalog` 성공을 대신하지 않는다.

## 실패 알림 진단

아래 명령은 조회만 한다. `RUN_ID`는 알림의 실제 실행 번호로 바꾼다.

```bash
gh pr view 238 --repo xai-org/plugin-marketplace \
  --json headRefOid,headRefName,state,statusCheckRollup
gh run list --repo xai-org/plugin-marketplace --branch add/korean-prose-editor \
  --json databaseId,headSha,status,conclusion,createdAt,url
gh api repos/xai-org/plugin-marketplace/actions/runs/RUN_ID
gh api repos/xai-org/plugin-marketplace/actions/runs/RUN_ID/jobs
```

- `action_required`: 메인테이너의 실행 승인이 필요하다. 스킬 검증 결과는 아직 없다.
- `failure`와 실제 실패 job: `gh run view RUN_ID --repo xai-org/plugin-marketplace --log-failed`로
  단계와 오류를 읽고, 같은 입력에서 재현한 뒤 수정한다.
- `failure`지만 job 0건·로그 없음: 실행 자체가 시작됐는지 확인한다. 생성·갱신 시각과 승인 상태를
  대조하며, 자료가 없다는 사실을 검사 통과나 소스 오류로 바꾸지 않는다.

[GitHub 안내](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/approve-runs-from-forks)에 따르면
30일 넘게 승인 대기한 실행은 자동 삭제된다. 2026-09-15 알림의 `910fe77`은 8월 16일 실행이었고,
9월 15일 실패로 갱신됐으며 job은 0건이었다. 이후 PR 커밋 `e5e7ec1`의 실행은 `action_required`였다.
이 기록은 승인 대기 만료와 부합하지만, 직접 오류 로그가 없어 확정된 소스 결함으로 기록하지 않는다.

## 승인과 완료 기록

소스 푸시·태그·릴리스·PR 갱신·댓글은 공개 쓰기다. 대상 커밋과 문안을 검토한 승인이 있을 때
실행한다. 공식 저장소의 Actions 승인은 쓰기 권한이 있는 메인테이너가 처리한다.
승인 대기를 해결하기 위해 저장소 권한 정책을 바꾸거나 빈 커밋을 반복해서 보내지 않는다.

유지보수 기록에는 소스 SHA, 카탈로그 SHA, PR URL, 실행 ID, 원본 로그 위치, 로컬 검사 결과,
공식 CI 결과와 남은 승인 항목을 적는다. 병합 후 실제 설치에서 스킬·명령·에이전트가 보이는지도
확인한다.
