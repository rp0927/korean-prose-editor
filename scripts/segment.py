#!/usr/bin/env python3
"""Split Korean prose into lossless editing slots.

The module treats Markdown control lines as immutable records and scans the
remaining text for sentence boundaries.  Every source character belongs to
exactly one record, so ``reconstruct(segment(text))`` must equal ``text``.

CLI:
  python3 segment.py INPUT [--outdir DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import script_guard as script_guard_module  # noqa: E402


SEGMENT_ENDINGS = frozenset(".?!… 。".replace(" ", ""))
CLOSING_MARKS = frozenset("\"'”’」』）)]}*_~`")
WORKSHEET_BREAKS = re.compile(r"[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]+")


def worksheet_visible(text):
    """Make a one-line preview without copying hidden field controls."""
    visible = WORKSHEET_BREAKS.sub(" ", text)
    return "".join(
        " " if unicodedata.category(character) in {"Cc", "Cf", "Zl", "Zp"} else character
        for character in visible
    )
FENCE_LINE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
LIST_LINE = re.compile(r"^\s*(?:[-+*]\s+|\d+[.)]\s+)")
HEADING_LINE = re.compile(r"^\s*#{1,6}\s+")
QUOTE_LINE = re.compile(r"^\s*>\s?")
TABLE_ROW = re.compile(r"^\s*\|?.+\|.+\|?\s*$")
TABLE_DELIMITER = re.compile(
    r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$"
)
RULE_LINE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
INDENTED_CODE_LINE = re.compile(r"^(?: {4}|\t)")
SETEXT_LINE = re.compile(r"^\s*(?:=+|-+)\s*$")
INITIALISM_AT_END = re.compile(r"(?:[A-Za-z]{1,3}\.){2,}$")
SHORT_ABBREVIATIONS = frozenset(
    {
        "al",
        "cf",
        "dr",
        "eq",
        "etc",
        "fig",
        "mr",
        "mrs",
        "ms",
        "no",
        "pp",
        "st",
        "vol",
        "vs",
    }
)
PAIRED_QUOTES = {"\"": "\"", "“": "”", "‘": "’", "「": "」", "『": "』"}


def _line_without_ending(line):
    return line.rstrip("\r\n")


def physical_lines(text, *, keepends=False):
    """Split only on CR/LF, not on Unicode characters that ``splitlines`` treats as lines."""
    start = 0
    for match in re.finditer(r"\r\n|\r|\n", text):
        end = match.end() if keepends else match.start()
        yield text[start:end]
        start = match.end()
    if start < len(text):
        yield text[start:]


def _is_control_line(line, in_fence):
    """Return whether a physical line must bypass prose editing."""
    body = _line_without_ending(line)
    if in_fence or FENCE_LINE.match(body):
        return True
    if not body.strip():
        return True
    return any(
        matcher.match(body)
        for matcher in (
            HEADING_LINE,
            LIST_LINE,
            QUOTE_LINE,
            TABLE_DELIMITER,
            RULE_LINE,
            INDENTED_CODE_LINE,
        )
    )


def _is_protected_period(text, position, sentence_start):
    """Identify periods used inside numbers and conventional abbreviations."""
    previous = text[position - 1] if position else ""
    following = text[position + 1] if position + 1 < len(text) else ""
    if previous.isdigit() and following.isdigit():
        return True
    if previous.isascii() and previous.isalnum() and following.isascii() and following.isalnum():
        return True
    numeric_prefix = re.fullmatch(r"\s*((?:19|20)\d{2})", text[sentence_start:position])
    if numeric_prefix and numeric_prefix.group(1).startswith(("19", "20")):
        return True
    left = text[sentence_start : position + 1]
    token_match = re.search(r"([A-Za-z.]+)\.$", left)
    if not token_match:
        return False
    token = token_match.group(1)
    if INITIALISM_AT_END.search(token + "."):
        return True
    return token.rstrip(".").lower() in SHORT_ABBREVIATIONS


def _escaped(text, position):
    count = 0
    cursor = position - 1
    while cursor >= 0 and text[cursor] == "\\":
        count += 1
        cursor -= 1
    return count % 2 == 1


def _protected_span_end(text, position):
    """Return the end of a paired quote/code/math span starting at position."""
    if text.startswith(("\\(", "\\["), position):
        for start, end in script_guard_module.latex_math_spans(text):
            if start == position:
                return end
    opener = text[position]
    if opener in PAIRED_QUOTES and not _escaped(text, position):
        closer = PAIRED_QUOTES[opener]
        cursor = position + 1
        while cursor < len(text):
            if text[cursor] == closer and not _escaped(text, cursor):
                return cursor + 1
            cursor += 1
        return None

    if opener not in "`$" or _escaped(text, position):
        return None
    run_end = position + 1
    while run_end < len(text) and text[run_end] == opener:
        run_end += 1
    run_length = run_end - position
    if opener == "$" and run_length not in (1, 2):
        return None
    delimiter = opener * run_length
    line_end = len(text)
    if opener == "$" and run_length == 1:
        newline = text.find("\n", run_end)
        carriage = text.find("\r", run_end)
        candidates = [value for value in (newline, carriage) if value >= 0]
        if candidates:
            line_end = min(candidates)
    search = run_end
    while search < line_end:
        closing = text.find(delimiter, search, line_end)
        if closing < 0:
            return None
        left_same = closing > 0 and text[closing - 1] == opener
        after = closing + run_length
        right_same = after < len(text) and text[after] == opener
        if not left_same and not right_same and not _escaped(text, closing):
            return after
        search = closing + 1
    return None


def _terminal_inside_protected_span(text, position, span_end, sentence_start):
    """Return a sentence boundary when a protected span itself ends a sentence."""
    if span_end <= position + 1:
        return None
    # A period inside an inline token such as ``sample.txt`` is not a sentence
    # ending when ordinary prose precedes that token.  Whole-span sentences
    # (for example `` `끝이다.` ``) still form their own slots.
    if any(character.isalnum() for character in text[sentence_start:position]):
        return None
    cursor = span_end - 2
    while cursor > position and text[cursor].isspace():
        cursor -= 1
    if cursor <= position or text[cursor] not in SEGMENT_ENDINGS:
        return None
    following = span_end
    while following < len(text) and text[following] in CLOSING_MARKS:
        following += 1
    if following == len(text) or text[following].isspace():
        suffix_end = following
        while suffix_end < len(text) and text[suffix_end].isspace():
            suffix_end += 1
        return following, suffix_end
    return None


def _next_sentence_boundary(text, start):
    """Return ``(core_end, suffix_end)`` or ``None`` from ``start``."""
    cursor = start
    length = len(text)
    while cursor < length:
        protected_end = _protected_span_end(text, cursor)
        if protected_end is not None:
            span_boundary = _terminal_inside_protected_span(
                text, cursor, protected_end, start
            )
            if span_boundary is not None:
                return span_boundary
            cursor = protected_end
            continue
        if text[cursor] not in SEGMENT_ENDINGS:
            cursor += 1
            continue

        marks_start = cursor
        while cursor < length and text[cursor] in SEGMENT_ENDINGS:
            cursor += 1
        marks_end = cursor
        while cursor < length and text[cursor] in CLOSING_MARKS:
            cursor += 1

        followed_by_break = cursor == length or text[cursor].isspace()
        starts_without_space = cursor < length and (
            text[cursor].isalnum() or text[cursor] in "\"'“‘「『([{"
        )
        marks = text[marks_start:marks_end]
        if not followed_by_break and not starts_without_space:
            continue
        if marks == "." and _is_protected_period(text, marks_start, start):
            continue

        core_end = cursor
        while cursor < length and text[cursor].isspace():
            cursor += 1
        return core_end, cursor
    return None


def _unterminated_records(prefix, body, trailing):
    """Create one slot per physical line when no terminal mark is available."""
    if "\n" not in body and "\r" not in body:
        return [(prefix, body, trailing)] if body else [(prefix, "", trailing)]

    records = []
    physical = list(physical_lines(body, keepends=True))
    for number, line in enumerate(physical):
        content = line.rstrip("\r\n")
        newline = line[len(content) :]
        if number == len(physical) - 1:
            newline += trailing
        records.append((prefix if number == 0 else "", content, newline))
    return records


def split_sentences(block):
    """Return ``(prefix, core, suffix)`` tuples whose concatenation is ``block``."""
    if not block:
        return []

    lead_match = re.match(r"\s*", block)
    lead = lead_match.group(0) if lead_match else ""
    records = []
    start = len(lead)
    first_prefix = lead

    while start < len(block):
        boundary = _next_sentence_boundary(block, start)
        if boundary is None:
            remainder = block[start:]
            tail_match = re.search(r"\s*$", remainder)
            trailing = tail_match.group(0) if tail_match else ""
            content_end = len(remainder) - len(trailing)
            body = remainder[:content_end]
            if body:
                records.extend(_unterminated_records(first_prefix, body, trailing))
            elif records:
                prefix, core, suffix = records[-1]
                records[-1] = (prefix, core, suffix + remainder)
            elif first_prefix or trailing:
                records.append((first_prefix, "", trailing))
            break

        core_end, suffix_end = boundary
        records.append((first_prefix, block[start:core_end], block[core_end:suffix_end]))
        first_prefix = ""
        start = suffix_end

    if not records and lead == block:
        records.append((lead, "", ""))
    return records


def segment(text):
    """Convert a document to ordered prose and immutable structure records."""
    records = []
    prose_lines = []
    next_index = 1
    active_fence = None
    active_table = False

    def emit_prose():
        nonlocal next_index
        if not prose_lines:
            return
        block = "".join(prose_lines)
        del prose_lines[:]
        for prefix, core, suffix in split_sentences(block):
            records.append(
                {
                    "idx": next_index,
                    "kind": "prose",
                    "prefix": prefix,
                    "core": core,
                    "suffix": suffix,
                }
            )
            next_index += 1

    source_lines = list(physical_lines(text, keepends=True))
    for position, line in enumerate(source_lines):
        body = _line_without_ending(line)
        fence_match = FENCE_LINE.match(body)
        next_body = (
            _line_without_ending(source_lines[position + 1])
            if position + 1 < len(source_lines)
            else ""
        )
        if active_fence is None and TABLE_DELIMITER.match(body) and prose_lines:
            header = prose_lines.pop()
            emit_prose()
            for raw in (header, line):
                records.append({"idx": next_index, "kind": "structure", "raw": raw})
                next_index += 1
            active_table = True
            continue
        if active_table:
            if body.strip() and TABLE_ROW.match(body):
                records.append({"idx": next_index, "kind": "structure", "raw": line})
                next_index += 1
                continue
            active_table = False

        if active_fence is None and SETEXT_LINE.match(body) and prose_lines:
            buffered = list(prose_lines)
            prose_lines.clear()
            for raw in (*buffered, line):
                records.append({"idx": next_index, "kind": "structure", "raw": raw})
                next_index += 1
            continue

        if _is_control_line(line, active_fence is not None):
            emit_prose()
            records.append({"idx": next_index, "kind": "structure", "raw": line})
            next_index += 1
            if fence_match:
                fence = fence_match.group(1)
                marker = fence[0]
                if active_fence is None:
                    active_fence = (marker, len(fence))
                elif marker == active_fence[0] and len(fence) >= active_fence[1] and not fence_match.group(2).strip():
                    active_fence = None
        else:
            prose_lines.append(line)
    emit_prose()
    return records


def reconstruct(segments):
    """Join records without normalizing any character."""
    output = []
    for record in segments:
        if record.get("kind") == "prose":
            output.extend(
                (record.get("prefix", ""), record.get("core", ""), record.get("suffix", ""))
            )
        else:
            output.append(record.get("raw", ""))
    return "".join(output)


def build_worksheet(segments):
    """Render editable fields while retaining stable segment identifiers."""
    rows = [
        "# 한국어 산문 편집 작업표",
        "",
        "> 각 prose 항목의 윤문과 규칙을 기록하세요.",
        "> 수정하지 않은 문장은 규칙에 `변경없음`을 적습니다.",
        "> 항목을 합치거나 나누지 말고, structure 항목은 수정하지 않습니다.",
        "",
        "---",
        "",
    ]
    for record in segments:
        index = record["idx"]
        if record["kind"] == "structure":
            preview = worksheet_visible(record.get("raw", "").rstrip("\r\n"))
            rows.extend((f"<!-- SEG {index} structure (수정 금지): {preview} -->", ""))
            continue
        visible = worksheet_visible(record.get("core", ""))
        multiline = "yes" if "\n" in record.get("core", "") or "\r" in record.get("core", "") else "no"
        rows.extend(
            (
                f"<!-- SEG {index} prose multiline={multiline} -->",
                f"원문: {visible}",
                "윤문: ",
                "규칙: ",
                "",
            )
        )
    return "\n".join(rows) + "\n"


def _atomic_text(path, content):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".segment-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main(argv=None):
    parser = argparse.ArgumentParser(description="원문을 무손실 편집 항목으로 분리")
    parser.add_argument("input", help="UTF-8 입력 파일")
    parser.add_argument("--outdir", default=None, help="산출물 디렉터리")
    args = parser.parse_args(argv)

    try:
        with open(args.input, "r", encoding="utf-8", newline="") as handle:
            source = handle.read()
    except OSError as exc:
        print(f"오류: 입력 파일을 읽을 수 없습니다 — {exc}", file=sys.stderr)
        return 2

    records = segment(source)
    if reconstruct(records) != source:
        print("오류: 분리 결과가 원문을 그대로 복원하지 못했습니다.", file=sys.stderr)
        return 2

    outdir = args.outdir or os.path.dirname(os.path.abspath(args.input))
    os.makedirs(outdir, exist_ok=True)
    prose_count = sum(record["kind"] == "prose" for record in records)
    payload = {
        "source": os.path.basename(args.input),
        "n_prose": prose_count,
        "n_total": len(records),
        "segments": records,
    }
    segment_path = os.path.join(outdir, "segments.json")
    worksheet_path = os.path.join(outdir, "worksheet.md")
    _atomic_text(segment_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    _atomic_text(worksheet_path, build_worksheet(records))

    print(f"분리 완료: prose {prose_count}개 · 전체 {len(records)}개")
    print(f"  segments.json → {segment_path}")
    print(f"  worksheet.md → {worksheet_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
