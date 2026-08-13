#!/usr/bin/env python3
"""Deterministic first-pass fill for a preservation-edit worksheet.

High-precision grammar/typo fixes only. Translationese, AI style, and
sentence-length judgment stay with the agent. Unreviewed cells (empty 윤문
and empty 규칙) can be stamped `변경없음` for a complete deterministic run.

Usage:
  python3 fill_worksheet.py worksheet.md
  python3 fill_worksheet.py worksheet.md --mark-rest-unchanged
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import script_guard as scripts  # noqa: E402

SEG_HEADER_RE = re.compile(
    r"^\s*<!--\s*SEG\s+(\d+)\s+(prose|structure)\b(?P<meta>.*?)\s*-->\s*$"
)
UNSAFE_FIELD_BREAKS = frozenset("\v\f\x1c\x1d\x1e\x85\u2028\u2029")

# Only context-free replacements belong here.  Ambiguous spelling candidates
# remain scanner hints for human review and are never changed automatically.
DETERMINISTIC_FIXES: list[tuple[str, str, str]] = [
    ("G-2", r"됬", "됐"),
]


def apply_deterministic(sentence: str) -> tuple[str, list[str]]:
    """Return (rewritten, rule ids). Rule ids stay unique and in first-hit order."""
    updated, hits = scripts.normalize_prose(sentence)
    for rule_id, pattern, repl in DETERMINISTIC_FIXES:
        protected = scripts.protected_prose_spans(updated)
        applied = 0

        def replace_unprotected(match):
            nonlocal applied
            if any(start <= match.start() < end for start, end in protected):
                return match.group(0)
            applied += 1
            return match.expand(repl)

        new_updated = re.sub(pattern, replace_unprotected, updated)
        count = applied
        if count:
            updated = new_updated
            if rule_id not in hits:
                hits.append(rule_id)
    return updated, hits


def _rewrite_worksheet(text: str, updates: dict[int, tuple[str, str]]) -> str:
    lines = text.split("\n")
    out: list[str] = []
    cur_idx = None
    cur_kind = None
    i = 0
    while i < len(lines):
        line = lines[i]
        header = SEG_HEADER_RE.search(line)
        if header:
            cur_idx = int(header.group(1))
            cur_kind = header.group(2)
            out.append(line)
            i += 1
            continue
        if cur_kind == "prose" and cur_idx in updates:
            yun, rule = updates[cur_idx]
            if line.startswith("윤문:"):
                out.append(f"윤문: {yun}")
                i += 1
                continue
            if line.startswith("규칙:"):
                out.append(f"규칙: {rule}")
                i += 1
                continue
        out.append(line)
        i += 1
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def fill_worksheet(
    text: str,
    *,
    mark_rest_unchanged: bool = False,
    overwrite: bool = False,
    skip_deterministic: bool = False,
) -> tuple[str, dict]:
    """Fill empty prose slots. Returns (new_text, progress)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import reassemble as rea  # noqa: WPS433

    parsed = rea.parse_worksheet(text)
    originals: dict[int, str] = {}
    multiline: set[int] = set()
    cur_idx = None
    cur_kind = None
    for line in text.split("\n"):
        header = SEG_HEADER_RE.search(line)
        if header:
            cur_idx = int(header.group(1))
            cur_kind = header.group(2)
            if cur_kind == "prose" and "multiline=yes" in (header.group("meta") or ""):
                multiline.add(cur_idx)
            continue
        if cur_kind == "prose" and line.startswith("원문:") and cur_idx is not None:
            originals[cur_idx] = line[len("원문:"):].strip()

    updates: dict[int, tuple[str, str]] = {}
    auto = 0
    stamped = 0
    already = 0
    remaining = 0

    for idx, original in originals.items():
        yun, rule = parsed.get(idx, ("", ""))
        reviewed = bool(yun.strip() or rule.strip())
        if reviewed and not overwrite:
            already += 1
            continue
        if idx in multiline:
            if mark_rest_unchanged:
                updates[idx] = ("", "변경없음")
                stamped += 1
            else:
                remaining += 1
            continue
        if skip_deterministic:
            new_text, hits = scripts.normalize_prose(original)
        else:
            new_text, hits = apply_deterministic(original)
        if hits:
            updates[idx] = (new_text, ", ".join(hits))
            auto += 1
            continue
        if mark_rest_unchanged:
            # Keep 윤문 empty so reassemble uses segments.json core.
            updates[idx] = ("", "변경없음")
            stamped += 1
        else:
            remaining += 1

    progress = {
        "prose": len(originals),
        "auto_fixed": auto,
        "stamped_unchanged": stamped,
        "already_reviewed": already,
        "remaining_unreviewed": remaining,
    }
    return _rewrite_worksheet(text, updates), progress


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="워크시트 결정적 1차 채움")
    ap.add_argument("worksheet")
    ap.add_argument("--mark-rest-unchanged", action="store_true")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--progress", default=None, help="progress.json 경로(기본: 워크시트 옆)")
    args = ap.parse_args(argv)

    with open(args.worksheet, "r", encoding="utf-8") as handle:
        text = handle.read()
    new_text, progress = fill_worksheet(
        text,
        mark_rest_unchanged=args.mark_rest_unchanged,
        overwrite=args.overwrite,
    )
    with open(args.worksheet, "w", encoding="utf-8") as handle:
        handle.write(new_text)

    progress_path = args.progress or os.path.join(
        os.path.dirname(os.path.abspath(args.worksheet)), "progress.json"
    )
    with open(progress_path, "w", encoding="utf-8") as handle:
        json.dump(progress, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print(
        "1차 채움: "
        f"자동 {progress['auto_fixed']} · "
        f"변경없음 {progress['stamped_unchanged']} · "
        f"기존 {progress['already_reviewed']} · "
        f"미검토 {progress['remaining_unreviewed']}"
    )
    print(f"  progress → {progress_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
