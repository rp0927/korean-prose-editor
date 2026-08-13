#!/usr/bin/env python3
"""Add non-destructive regex hints to prose rows in a worksheet.

Patterns only point reviewers toward likely issues.  This command never fills
``윤문:`` or ``규칙:``.  Running it repeatedly produces the same file after the
first pass.

CLI:
  python3 scan.py WORKSHEET [--patterns FILE]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import segment as segment_module  # noqa: E402


SEG_HEADER_RE = re.compile(
    r"^\s*<!--\s*SEG\s+(\d+)\s+(prose|structure)\b"
    r"(?:\s+multiline=(?:yes|no))?"
    r"(?:\s+\(수정 금지\):.*)?\s*-->\s*$"
)
PATTERN_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,63}\Z")
UNSAFE_PATTERN_TEXT = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
RESERVED_PATTERN_IDS = frozenset({"seg", "source", "original", "rewrite", "rule", "hint"})


def _validate_pattern_metadata(identifier, name=""):
    """Return safe display metadata or reject worksheet-control input."""
    identifier = str(identifier)
    name = str(name)
    if (
        not PATTERN_ID_RE.fullmatch(identifier)
        or identifier.lower() in RESERVED_PATTERN_IDS
        or identifier.lower().startswith("seg-")
    ):
        raise ValueError(f"허용되지 않는 패턴 id: {identifier!r}")
    if len(name) > 160 or UNSAFE_PATTERN_TEXT.search(name) or "<!--" in name or "-->" in name:
        raise ValueError(f"허용되지 않는 패턴 이름: {name!r}")
    return identifier, name


def load_patterns(path):
    """Load valid pattern entries as ``(id, name, compiled_regex)`` tuples."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"패턴 파일을 읽을 수 없습니다: {exc}")

    entries = document.get("patterns", []) if isinstance(document, dict) else []
    loaded = []
    for position, entry in enumerate(entries, 1):
        if not isinstance(entry, dict) or not isinstance(entry.get("regex"), str):
            print(f"경고: 패턴 {position} 형식이 올바르지 않아 제외했습니다.", file=sys.stderr)
            continue
        identifier, name = _validate_pattern_metadata(
            entry.get("id") or f"pattern-{position}", entry.get("name") or ""
        )
        try:
            matcher = re.compile(entry["regex"])
        except re.error as exc:
            print(f"경고: 패턴 {identifier}을 컴파일할 수 없습니다 — {exc}", file=sys.stderr)
            continue
        loaded.append((identifier, name, matcher))
    return loaded


def _body(line):
    return line.rstrip("\r\n")


def _line_ending(line):
    if line.endswith("\r\n"):
        return "\r\n"
    if line.endswith("\n"):
        return "\n"
    if line.endswith("\r"):
        return "\r"
    return ""


def _matched_ids(sentence, patterns):
    ordered = []
    seen = set()
    for identifier, _name, matcher in patterns:
        if identifier not in seen and matcher.search(sentence):
            ordered.append(identifier)
            seen.add(identifier)
    return ordered


def annotate(text, patterns):
    """Return ``(annotated_text, inserted_hint_count)``.

    A prose source line with an existing adjacent ``힌트:`` line is left as-is.
    Line endings from the worksheet are retained when a hint is inserted.
    """
    safe_patterns = []
    for identifier, name, matcher in patterns:
        identifier, name = _validate_pattern_metadata(identifier, name)
        if not hasattr(matcher, "search"):
            raise ValueError(f"패턴 {identifier!r}에 컴파일된 정규식이 없습니다.")
        safe_patterns.append((identifier, name, matcher))

    source_lines = list(segment_module.physical_lines(text, keepends=True))
    output = []
    current_kind = None
    inserted = 0

    for position, line in enumerate(source_lines):
        header = SEG_HEADER_RE.search(_body(line))
        if header:
            current_kind = header.group(2)

        content = _body(line)
        is_original = current_kind == "prose" and content.startswith("원문:")
        if not is_original:
            output.append(line)
            continue

        following = _body(source_lines[position + 1]) if position + 1 < len(source_lines) else ""
        if following.startswith("힌트:"):
            output.append(line)
            continue

        identifiers = _matched_ids(content[len("원문:") :].strip(), safe_patterns)
        if not identifiers:
            output.append(line)
            continue

        ending = _line_ending(line) or "\n"
        if _line_ending(line):
            output.append(line)
        else:
            output.append(line + ending)
        output.append("힌트: " + ", ".join(identifiers) + ending)
        inserted += 1

    return "".join(output), inserted


def _atomic_replace(path, content):
    directory = os.path.dirname(os.path.abspath(path))
    descriptor, temporary = tempfile.mkstemp(prefix=".scan-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main(argv=None):
    parser = argparse.ArgumentParser(description="편집 작업표에 정규식 검토 힌트 추가")
    parser.add_argument("worksheet")
    default_patterns = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "references",
        "regex-patterns.json",
    )
    parser.add_argument("--patterns", default=default_patterns)
    args = parser.parse_args(argv)

    try:
        patterns = load_patterns(args.patterns)
        with open(args.worksheet, "r", encoding="utf-8", newline="") as handle:
            worksheet = handle.read()
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2

    updated, inserted = annotate(worksheet, patterns)
    try:
        _atomic_replace(args.worksheet, updated)
    except OSError as exc:
        print(f"오류: 작업표를 기록할 수 없습니다 — {exc}", file=sys.stderr)
        return 2
    print(f"힌트 추가: {inserted}개 문장 · 사용 패턴 {len(patterns)}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
