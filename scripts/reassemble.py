#!/usr/bin/env python3
"""Validate a completed worksheet and assemble its final document.

Exit codes:
  0  output committed
  2  worksheet, segment, or one-sentence contract failure
  3  requested edits exceed the change limit
  4  one or more prose rows were not reviewed

The destination is replaced only after every validation succeeds.
"""
from __future__ import annotations

import argparse
import difflib
import heapq
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import namedtuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import segment as segment_module  # noqa: E402


SEG_HEADER_RE = re.compile(
    r"^\s*<!--\s*SEG\s+(\d+)\s+(prose|structure)\b(?P<meta>.*?)\s*-->\s*$"
)
UNSAFE_FIELD_BREAKS = frozenset("\v\f\x1c\x1d\x1e\x85\u2028\u2029")
WorksheetEntry = namedtuple("WorksheetEntry", "index rewrite rule")


def _worksheet_entries(text):
    """Parse prose rows and reject duplicate identifiers."""
    unsafe = any(character in text for character in UNSAFE_FIELD_BREAKS) or any(
        character not in "\t\r\n"
        and unicodedata.category(character) in {"Cc", "Cf", "Zl", "Zp"}
        for character in text
    )
    if unsafe:
        raise ValueError("작업표 필드에 허용되지 않는 제어 또는 줄 구분 문자가 있습니다")
    entries = []
    current_index = None
    current_kind = None
    active_field = None
    rewrite_lines = []
    rule_lines = []
    used = set()

    def finish_current():
        if current_kind != "prose" or current_index is None:
            return
        if current_index in used:
            raise ValueError(f"중복 세그먼트 번호: {current_index}")
        used.add(current_index)
        entries.append(
            WorksheetEntry(
                current_index,
                "\n".join(rewrite_lines).strip(),
                "\n".join(rule_lines).strip(),
            )
        )

    for line in text.split("\n"):
        header = SEG_HEADER_RE.search(line)
        if header:
            finish_current()
            current_index = int(header.group(1))
            current_kind = header.group(2)
            active_field = None
            rewrite_lines = []
            rule_lines = []
            continue
        if current_kind != "prose":
            continue
        if line.startswith("원문:") or line.startswith("힌트:"):
            active_field = None
        elif line.startswith("윤문:"):
            active_field = "rewrite"
            rewrite_lines.append(line[len("윤문:") :].lstrip())
        elif line.startswith("규칙:"):
            active_field = "rule"
            rule_lines.append(line[len("규칙:") :].lstrip())
        elif active_field == "rewrite":
            rewrite_lines.append(line)
        elif active_field == "rule":
            rule_lines.append(line)
    finish_current()
    return entries


def parse_worksheet(text):
    """Return ``{segment_id: (rewrite, rule)}`` for prose rows."""
    return {entry.index: (entry.rewrite, entry.rule) for entry in _worksheet_entries(text)}


def _validate_segment_document(payload):
    records = payload.get("segments") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        raise ValueError("segments 배열이 없습니다")
    indexes = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("세그먼트 항목이 객체가 아닙니다")
        index = record.get("idx")
        kind = record.get("kind")
        if isinstance(index, bool) or not isinstance(index, int) or index in indexes:
            raise ValueError("세그먼트 번호가 없거나 중복됩니다")
        if kind not in {"prose", "structure"}:
            raise ValueError(f"알 수 없는 세그먼트 종류: {kind}")
        if kind == "prose":
            fields = (record.get("prefix"), record.get("core"), record.get("suffix"))
            if not all(isinstance(value, str) for value in fields):
                raise ValueError(f"prose 세그먼트 {index}의 텍스트 필드가 올바르지 않습니다")
        if kind == "structure" and not isinstance(record.get("raw"), str):
            raise ValueError(f"structure 세그먼트 {index}의 raw가 올바르지 않습니다")
        indexes.add(index)
    return records


def _single_prose_slot(text):
    records = segment_module.segment(text)
    prose_count = sum(record.get("kind") == "prose" for record in records)
    structure_count = sum(record.get("kind") == "structure" for record in records)
    return prose_count == 1 and structure_count == 0


def _difference_units(before, after):
    """Estimate changed characters from SequenceMatcher edit blocks."""
    matcher = difflib.SequenceMatcher(a=before, b=after, autojunk=False)
    changed = 0
    extent = max(len(before), len(after), 1)
    for tag, left_start, left_end, right_start, right_end in matcher.get_opcodes():
        if tag != "equal":
            changed += max(left_end - left_start, right_end - right_start)
    return changed, extent


def levenshtein(before, after):
    """Return the exact single-character edit distance.

    This compatibility API uses a shortest-path search.  Matching characters
    advance at no cost; insertion, deletion, and substitution each cost one.
    """
    rows = len(before)
    columns = len(after)
    frontier = [(0, 0, 0)]
    cheapest = {(0, 0): 0}
    while frontier:
        cost, row, column = heapq.heappop(frontier)
        if cost != cheapest.get((row, column)):
            continue
        if row == rows and column == columns:
            return cost
        candidates = []
        if row < rows and column < columns:
            step = 0 if before[row] == after[column] else 1
            candidates.append((cost + step, row + 1, column + 1))
        if row < rows:
            candidates.append((cost + 1, row + 1, column))
        if column < columns:
            candidates.append((cost + 1, row, column + 1))
        for next_cost, next_row, next_column in candidates:
            state = (next_row, next_column)
            if next_cost < cheapest.get(state, next_cost + 1):
                cheapest[state] = next_cost
                heapq.heappush(frontier, (next_cost, next_row, next_column))
    return max(rows, columns)


def _atomic_write(path, text):
    destination = os.path.abspath(path)
    directory = os.path.dirname(destination)
    os.makedirs(directory, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".final-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _show_indexes(indexes):
    shown = ", ".join(str(index) for index in indexes[:12])
    if len(indexes) > 12:
        shown += f" 외 {len(indexes) - 12}개"
    return shown


def main(argv=None):
    parser = argparse.ArgumentParser(description="검토 작업표를 원문 구조에 맞춰 조립")
    parser.add_argument("segments", help="segment.py가 만든 segments.json")
    parser.add_argument("worksheet", help="검토가 끝난 worksheet.md")
    parser.add_argument("--out", default=None, help="출력 경로")
    parser.add_argument("--max-change", type=float, default=0.5, help="최대 변경 비율")
    parser.add_argument("--allow-unreviewed", action="store_true")
    args = parser.parse_args(argv)

    if not 0.0 <= args.max_change <= 1.0:
        print("오류: --max-change는 0과 1 사이여야 합니다.", file=sys.stderr)
        return 2

    try:
        with open(args.segments, "r", encoding="utf-8") as handle:
            records = _validate_segment_document(json.load(handle))
        with open(args.worksheet, "r", encoding="utf-8") as handle:
            worksheet = handle.read()
        edits = parse_worksheet(worksheet)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"오류: 입력을 해석할 수 없습니다 — {exc}", file=sys.stderr)
        return 2

    prose_ids = [record["idx"] for record in records if record["kind"] == "prose"]
    expected = set(prose_ids)
    supplied = set(edits)
    missing = sorted(expected - supplied)
    unknown = sorted(supplied - expected)
    if missing or unknown:
        print("오류: 작업표 항목이 원본 세그먼트와 일치하지 않습니다.", file=sys.stderr)
        if missing:
            print(f"  누락: {_show_indexes(missing)}", file=sys.stderr)
        if unknown:
            print(f"  알 수 없는 번호: {_show_indexes(unknown)}", file=sys.stderr)
        return 2

    untouched = [index for index in prose_ids if not edits[index][0] and not edits[index][1]]
    if untouched and not args.allow_unreviewed:
        print(
            f"오류: 미검토 문장 {len(untouched)}개 — 윤문 또는 규칙을 기록해야 합니다.",
            file=sys.stderr,
        )
        print(f"  세그먼트: {_show_indexes(untouched)}", file=sys.stderr)
        return 4

    chosen = {}
    invalid = []
    for record in records:
        if record["kind"] != "prose":
            continue
        rewrite, _rule = edits[record["idx"]]
        candidate = rewrite or record["core"]
        chosen[record["idx"]] = candidate
        if not _single_prose_slot(candidate):
            invalid.append(record["idx"])
    if invalid:
        print("오류: 각 윤문 항목은 prose 한 문장이어야 합니다.", file=sys.stderr)
        print(f"  세그먼트: {_show_indexes(invalid)}", file=sys.stderr)
        return 2

    output_parts = []
    changed_records = 0
    changed_units = 0
    compared_units = 0
    for record in records:
        if record["kind"] == "structure":
            output_parts.append(record["raw"])
            continue
        candidate = chosen[record["idx"]]
        output_parts.extend((record["prefix"], candidate, record["suffix"]))
        changed, extent = _difference_units(record["core"], candidate)
        changed_units += changed
        compared_units += extent
        if candidate != record["core"]:
            changed_records += 1

    final_text = "".join(output_parts)
    final_count = sum(
        record.get("kind") == "prose" for record in segment_module.segment(final_text)
    )
    if final_count != len(prose_ids):
        print(
            f"오류: 조립 뒤 문장 수가 달라졌습니다({len(prose_ids)}→{final_count}).",
            file=sys.stderr,
        )
        return 2

    change_ratio = changed_units / compared_units if compared_units else 0.0
    if change_ratio > args.max_change:
        print(
            f"ABORT: 변경률 {change_ratio:.1%} > 한계 {args.max_change:.0%} — 결과를 기록하지 않습니다.",
            file=sys.stderr,
        )
        return 3
    if change_ratio > 0.30:
        print(f"경고: 변경률 {change_ratio:.1%} — 의미 보존을 재검토하세요.", file=sys.stderr)

    destination = args.out or os.path.join(
        os.path.dirname(os.path.abspath(args.segments)), "final.md"
    )
    try:
        _atomic_write(destination, final_text)
    except OSError as exc:
        print(f"오류: 최종본을 기록할 수 없습니다 — {exc}", file=sys.stderr)
        return 2

    print(
        f"조립 완료: {len(prose_ids)}문장 · 변경 {changed_records}건 · 변경률 {change_ratio:.1%}"
    )
    print(f"  final.md → {os.path.abspath(destination)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
