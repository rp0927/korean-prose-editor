#!/usr/bin/env bash
# Korean Prose Gate — 문체 패턴 레지스트리 기반 검사
#
# 검출 대상: 모호한 만능 표현, 번역투, 산문에 남은 도식 기호
# SSOT: ../references/style-pattern-registry.json
#
# 본 스크립트는 기존 CLI/exit 계약을 보존하는 얇은 래퍼다 (호출부 무변경):
#   bash gate_korean_prose.sh <md_or_html_path> [추가 탐지기 인자]
# 종료:
#   0 — HARD 결함 없음 (SOFT 경고는 stdout)
#   1 — HARD 결함 1건 이상
#   2 — 사용법 에러
#
# 회귀 테스트: ../tests/test_style_patterns.py

set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PATH_INPUT="${1:-}"
if [ -z "$PATH_INPUT" ] || [ ! -e "$PATH_INPUT" ]; then
  echo "사용법: bash gate_korean_prose.sh <파일.md|html>" >&2
  exit 2
fi
shift || true

# ── 기본 경로: 레지스트리 구동 디텍터 (severity=all → HARD 차단, SOFT 경고, MONITOR 로그) ──
if command -v python3 >/dev/null 2>&1; then
  python3 "$DIR/detect_style_patterns.py" "$PATH_INPUT" --severity all "$@"
  exit $?
fi

# ── 폴백: python3 부재(헤드리스 예외) 시 bash로 HARD(박다)만 검사 ──
echo "⚠️  python3 미발견 — bash HARD 폴백 (박다 계열만 검사)" >&2
if grep -nE '(^|[^가-힣A-Za-z0-9_])박(다|는다|아|힌|아두|혀있|아야)' "$PATH_INPUT" 2>/dev/null | \
   grep -vE '(\.md|\.html|```|http|https|://|^\s*\|)' | head -5; then
  echo "❌ [HARD] 모호한 만능 동사 발견 (style-pattern-guide 참고)" >&2
  exit 1
fi
echo "한국어 문체 게이트(폴백): HARD=0 · $PATH_INPUT"
exit 0
