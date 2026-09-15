#!/usr/bin/env bash
# Create and verify a standalone release archive. This command never uploads data.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
OUTPUT_DIR="$SKILL_DIR/_archives"
MANIFEST="$SKILL_DIR/release-files.txt"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --output)
      if [ "$#" -lt 2 ]; then
        echo "오류: --output 뒤에 디렉터리가 필요합니다." >&2
        exit 2
      fi
      OUTPUT_DIR="$2"
      shift 2
      ;;
    -h|--help)
      echo "사용법: archive_learning_data.sh [--output DIR]"
      exit 0
      ;;
    *)
      echo "오류: 알 수 없는 인자: $1" >&2
      exit 2
      ;;
  esac
done

mkdir -p "$OUTPUT_DIR"
STAMP="$(date -u '+%Y%m%dT%H%M%SZ')"
ARCHIVE="$OUTPUT_DIR/korean-prose-editor-$STAMP.tar.gz"
PACKAGE_ROOT="$(mktemp -d)"
PACKAGE_DIR="$PACKAGE_ROOT/korean-prose-editor"
VERIFY_DIR="$(mktemp -d)"

cleanup() {
  rm -rf "$PACKAGE_ROOT" "$VERIFY_DIR"
}
trap cleanup EXIT

if [ ! -f "$MANIFEST" ]; then
  echo "오류: release-files.txt가 없습니다." >&2
  exit 2
fi

if [ -e "$ARCHIVE" ]; then
  echo "오류: 같은 이름의 압축 파일이 이미 있습니다: $ARCHIVE" >&2
  exit 2
fi

python3 "$SKILL_DIR/scripts/validate_release.py" "$SKILL_DIR"

mkdir "$PACKAGE_DIR"
COPYFILE_DISABLE=1 tar \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='._*' \
  --exclude='_workspace' \
  --exclude='_archives' \
  --exclude='.git' \
  --exclude='local-runs' \
  --exclude='release-artifacts' \
  --exclude='.previous-finish' \
  --exclude='.mypy_cache' \
  --exclude='.pytest_cache' \
  -cf - \
  -C "$SKILL_DIR" \
  -T "$MANIFEST" |
  COPYFILE_DISABLE=1 tar -xf - -C "$PACKAGE_DIR"

COPYFILE_DISABLE=1 tar \
  --exclude='._*' \
  -czf "$ARCHIVE" \
  -C "$PACKAGE_ROOT" \
  korean-prose-editor

COPYFILE_DISABLE=1 tar -xzf "$ARCHIVE" -C "$VERIFY_DIR"
VERIFY_ROOT="$VERIFY_DIR/korean-prose-editor"
python3 "$VERIFY_ROOT/scripts/validate_release.py" "$VERIFY_ROOT"
python3 -m compileall -q "$VERIFY_ROOT/scripts" "$VERIFY_ROOT/tests"
(
  cd "$VERIFY_ROOT"
  python3 -m unittest discover -s tests -p 'test*.py' -q
)

echo "검증된 로컬 릴리스 압축: $ARCHIVE"
