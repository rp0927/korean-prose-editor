#!/usr/bin/env python3
"""Catch mixed scripts and lookalikes that LLMs (especially CJK models) leak.

Safe auto-fix: Hangul NFC, fullwidth compatibility forms, and CJK punctuation.
Greek/Cyrillic lookalikes are never guessed or rewritten: foreign runs are
compared to the source, so existing text stays and newly introduced text fails.

Usage:
  python3 script_guard.py --text "ＡＢＣ 역할"
  python3 script_guard.py --target final.md --source 01_input.txt
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass

SCRIPT_PREFIXES = (
    "ARABIC",
    "ARMENIAN",
    "BENGALI",
    "BOPOMOFO",
    "CYRILLIC",
    "DEVANAGARI",
    "ETHIOPIC",
    "GEORGIAN",
    "GREEK",
    "GUJARATI",
    "GURMUKHI",
    "HEBREW",
    "HIRAGANA",
    "KATAKANA",
    "MALAYALAM",
    "SINHALA",
    "TAMIL",
    "TELUGU",
    "THAI",
)

# Chinese-model leftovers that are almost never Korean hanja 병기.
CJK_PARTICLES = frozenset("的是了在和与这那们个吗呢吧着过还没对就很不")

PUNCT_MAP = str.maketrans({
    "。": ".",
    "．": ".",
    "｡": ".",
    "、": ",",
    "､": ",",
    "，": ",",
    "：": ":",
    "；": ";",
    "！": "!",
    "？": "?",
    "（": "(",
    "）": ")",
    "【": "[",
    "】": "]",
    "「": '"',
    "」": '"',
    "『": '"',
    "』": '"',
    "｢": '"',
    "｣": '"',
    "〜": "-",
    "～": "-",
    "―": "–",
    "─": "–",
})

QUOTE_PAIRS = {"\"": "\"", "'": "'", "“": "”", "‘": "’", "「": "」", "『": "』"}

REFERENCE_TRAILING = ".,!?;:…。，、)]}」』"
HTTP_URL = re.compile(r"https?://[^\s<>\"'“”‘’`]+", re.IGNORECASE)
MAILTO_URI = re.compile(r"mailto:[^\s<>\"'“”‘’`]+", re.IGNORECASE)
EMAIL_ADDRESS = re.compile(
    r"(?<![\w.!#$%&'*+/=?^`{|}~-])"
    r"[\w.!#$%&'*+/=?^`{|}~-]+@"
    r"[^\W_](?:[^\W_-]{0,61}[^\W_])?"
    r"(?:\.[^\W_](?:[^\W_-]{0,61}[^\W_])?)+"
    r"(?![\w-])"
)
ACCOUNT_HANDLE = re.compile(
    r"(?<![A-Za-z0-9０-９Ａ-Ｚａ-ｚ._%+@-])"
    r"@[A-Za-z0-9０-９Ａ-Ｚａ-ｚ_]"
    r"(?:[A-Za-z0-9０-９Ａ-Ｚａ-ｚ_.-]{0,38}"
    r"[A-Za-z0-9０-９Ａ-Ｚａ-ｚ_])?"
)
PHONE_NUMBER = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[- .]?)?(?:0\d{1,2})[- ]?\d{3,4}[- ]?\d{4}(?!\d)"
)
ANGLE_AUTOLINK = re.compile(r"<[^<>\s]+>")
GENERIC_URI = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:[^\s<>]+")
REFERENCE_LINK_LABEL = re.compile(r"!?\[[^\]\n]*\]\[([^\]\n]+)\]")
REFERENCE_DEFINITION_LABEL = re.compile(r"(?m)^[ \t]{0,3}\[([^\]\n]+)\]:")
FILE_PATH = re.compile(
    r"(?<![A-Za-z0-9@])(?:"
    r"(?:~|\.{1,2})(?:/[A-Za-z0-9０-９Ａ-Ｚａ-ｚ가-힣._~@%+=,-]+)+"
    r"|/(?:[A-Za-z0-9０-９Ａ-Ｚａ-ｚ가-힣._~@%+=,-]+/)*"
    r"[A-Za-z0-9０-９Ａ-Ｚａ-ｚ가-힣._~@%+=,-]+"
    r"|[A-Za-zＡ-Ｚａ-ｚ가-힣._~@%+=,-]"
    r"[A-Za-z0-9０-９Ａ-Ｚａ-ｚ가-힣._~@%+=,-]*"
    r"(?:/[A-Za-z0-9０-９Ａ-Ｚａ-ｚ가-힣._~@%+=,-]+)+"
    r")"
)
REFERENCE_KOREAN_SUFFIXES = tuple(sorted((
    "이었다", "입니다", "으로", "부터", "까지", "보다", "마다",
    "이다", "이고", "이며", "이라", "라고", "였다", "은", "는", "이", "가",
    "을", "를", "의", "에", "도", "만", "와", "과", "로", "다", "요",
), key=len, reverse=True))

@dataclass(frozen=True)
class ScriptRun:
    script: str
    text: str
    line: int
    column: int


def character_script(character: str) -> str | None:
    name = unicodedata.name(character, "")
    if name.startswith(("CJK UNIFIED IDEOGRAPH", "CJK COMPATIBILITY IDEOGRAPH")):
        return "CJK"
    for prefix in SCRIPT_PREFIXES:
        if name.startswith(prefix):
            return prefix
    return None


def script_runs(text: str) -> list[ScriptRun]:
    runs: list[ScriptRun] = []
    for line_number, line in enumerate((text or "").splitlines(), start=1):
        start: int | None = None
        current: str | None = None
        for index, character in enumerate(line + " "):
            script = character_script(character)
            if script and start is None:
                start = index
                current = script
                continue
            if script == current and start is not None:
                continue
            if start is not None and current is not None:
                runs.append(ScriptRun(current, line[start:index], line_number, start + 1))
                start = None
                current = None
            if script:
                start = index
                current = script
    return runs


def unexpected_runs(target: str, source: str = "") -> list[ScriptRun]:
    allowed = Counter((run.script, run.text) for run in script_runs(source))
    leftover: list[ScriptRun] = []
    for run in script_runs(target):
        key = (run.script, run.text)
        if allowed[key] > 0:
            allowed[key] -= 1
        else:
            leftover.append(run)
    return leftover


def _fold_compat(character: str) -> str:
    """Fold fullwidth/compat forms. Do not touch …, en dash, or Latin ligatures."""
    code = ord(character)
    if 0xFF01 <= code <= 0xFF5E:
        return chr(code - 0xFEE0)
    if code == 0x3000:
        return " "
    name = unicodedata.name(character, "")
    if name.startswith((
        "HANGUL COMPATIBILITY",
        "HALFWIDTH HANGUL",
        "CJK COMPATIBILITY IDEOGRAPH",
    )):
        return unicodedata.normalize("NFKC", character)
    return character


def normalize(text: str) -> tuple[str, list[str]]:
    """Return (cleaned, rule ids). Safe, meaning-preserving Unicode cleanup."""
    if not text:
        return text, []
    hits: list[str] = []
    folded = "".join(_fold_compat(character) for character in text)
    updated = unicodedata.normalize("NFC", folded)
    if updated != text:
        hits.append("S-NFKC")
    translated = updated.translate(PUNCT_MAP)
    if translated != updated:
        hits.append("S-punct")
        updated = translated
    seen: list[str] = []
    for item in hits:
        if item not in seen:
            seen.append(item)
    return updated, seen


def _is_escaped(text: str, index: int) -> bool:
    backslashes = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        backslashes += 1
        cursor -= 1
    return backslashes % 2 == 1


def quote_spans(text: str) -> list[tuple[int, int]]:
    """Find paired quotation spans across lines, honoring backslash escapes."""
    spans: list[tuple[int, int]] = []
    index = 0
    while index < len(text):
        opener = text[index]
        closer = QUOTE_PAIRS.get(opener)
        if closer is None or _is_escaped(text, index):
            index += 1
            continue
        if opener == "'" and index and text[index - 1].isascii() and text[index - 1].isalpha():
            index += 1
            continue
        cursor = index + 1
        while cursor < len(text):
            if text[cursor] == closer and not _is_escaped(text, cursor):
                after = cursor + 1
                if closer == "'" and after < len(text) and text[after].isascii() and text[after].isalpha():
                    cursor += 1
                    continue
                spans.append((index, after))
                index = after
                break
            cursor += 1
        else:
            index += 1
    return spans


def latex_math_spans(text: str) -> list[tuple[int, int]]:
    """Find LaTeX ``\\(...\\)`` and ``\\[...\\]`` math spans."""
    spans: list[tuple[int, int]] = []
    index = 0
    pairs = {"(": ")", "[": "]"}
    while index + 1 < len(text):
        if text[index] != "\\" or text[index + 1] not in pairs or _is_escaped(text, index):
            index += 1
            continue
        closer = "\\" + pairs[text[index + 1]]
        cursor = index + 2
        while cursor < len(text):
            closing = text.find(closer, cursor)
            if closing < 0:
                index += 2
                break
            if not _is_escaped(text, closing):
                end = closing + 2
                spans.append((index, end))
                index = end
                break
            cursor = closing + 2
        else:
            index += 2
    return spans


def _trimmed_match_span(match: re.Match[str]) -> tuple[int, int] | None:
    start, end = match.span()
    while end > start and match.string[end - 1] in ".,!?;:…。，、":
        end -= 1
    raw = match.string[start:end]
    for suffix in REFERENCE_KOREAN_SUFFIXES:
        prefix = raw[:-len(suffix)] if raw.endswith(suffix) else ""
        if prefix and (prefix[-1].isascii() or prefix[-1] in ")]}"):
            end -= len(suffix)
            break
    bracket_pairs = (("(", ")"), ("[", "]"), ("{", "}"))
    changed = True
    while end > start and changed:
        changed = False
        for opener, closer in bracket_pairs:
            if match.string[end - 1] == closer:
                candidate = match.string[start:end]
                if candidate.count(closer) > candidate.count(opener):
                    end -= 1
                    changed = True
                    break
        if end > start and match.string[end - 1] in "」』":
            end -= 1
            changed = True
    return (start, end) if end > start else None


def markdown_destination_spans(text: str) -> list[tuple[int, int]]:
    """Return Markdown inline-link destinations without optional titles."""
    spans: list[tuple[int, int]] = []
    cursor = 0
    while True:
        opening = text.find("](", cursor)
        if opening < 0:
            break
        index = opening + 2
        while index < len(text) and text[index] in " \t":
            index += 1
        if index >= len(text):
            break
        if text[index] == "<":
            closing = text.find(">", index + 1)
            if closing >= 0 and closing > index + 1:
                spans.append((index + 1, closing))
                cursor = closing + 1
                continue
            cursor = index + 1
            continue

        start = index
        depth = 0
        while index < len(text):
            character = text[index]
            if character == "\\" and index + 1 < len(text):
                index += 2
                continue
            if character == "(" :
                depth += 1
            elif character == ")":
                if depth == 0:
                    break
                depth -= 1
            elif character in " \t\r\n" and depth == 0:
                break
            index += 1
        if index > start:
            spans.append((start, index))
        cursor = max(index + 1, opening + 2)
    return spans


def _overlaps(span: tuple[int, int], occupied: list[tuple[int, int]]) -> bool:
    start, end = span
    return any(start < other_end and other_start < end for other_start, other_end in occupied)


def reference_token_spans(text: str) -> dict[str, list[tuple[int, int]]]:
    """Locate exact, externally meaningful reference tokens in source order.

    Lower-priority token classes are omitted when a higher-priority span fully
    represents the same source text.  For example, an address inside a
    ``mailto:`` URI is represented by the URI only, and a path used as a
    Markdown destination is represented by the destination only.
    """
    destinations = markdown_destination_spans(text)
    urls = [
        span for match in HTTP_URL.finditer(text)
        if (span := _trimmed_match_span(match)) and not _overlaps(span, destinations)
    ]
    mailtos = [
        span for match in MAILTO_URI.finditer(text)
        if (span := _trimmed_match_span(match)) and not _overlaps(span, destinations)
    ]
    reference_labels = [match.span(1) for match in REFERENCE_LINK_LABEL.finditer(text)]
    reference_labels.extend(match.span(1) for match in REFERENCE_DEFINITION_LABEL.finditer(text))

    generic_autolinks: list[tuple[int, int]] = []
    for match in ANGLE_AUTOLINK.finditer(text):
        inner_start, inner_end = match.start() + 1, match.end() - 1
        inner = text[inner_start:inner_end]
        if GENERIC_URI.fullmatch(inner) and not _overlaps((inner_start, inner_end), urls + mailtos):
            generic_autolinks.append(match.span())

    email_blockers = mailtos
    emails = [
        span for match in EMAIL_ADDRESS.finditer(text)
        if (span := _trimmed_match_span(match)) and not _overlaps(span, email_blockers + destinations)
    ]
    handle_blockers = urls + mailtos + emails + destinations + generic_autolinks
    handles = [match.span() for match in ACCOUNT_HANDLE.finditer(text) if not _overlaps(match.span(), handle_blockers)]
    phone_blockers = urls + mailtos + destinations + generic_autolinks
    phones = [
        match.span() for match in PHONE_NUMBER.finditer(text)
        if not _overlaps(match.span(), phone_blockers)
    ]

    path_blockers = (
        urls + mailtos + emails + destinations + reference_labels
        + generic_autolinks + handles + phones
    )
    paths: list[tuple[int, int]] = []
    for match in FILE_PATH.finditer(text):
        span = _trimmed_match_span(match)
        if span and not _overlaps(span, path_blockers):
            paths.append(span)

    return {
        "url": urls,
        "mailto": mailtos,
        "email": emails,
        "link-destination": destinations,
        "reference-label": reference_labels,
        "generic-autolink": generic_autolinks,
        "path": paths,
        "handle": handles,
        "phone": phones,
    }


def reference_spans(text: str) -> list[tuple[int, int]]:
    """Return merged spans that Unicode prose normalization must not alter."""
    spans = [span for group in reference_token_spans(text).values() for span in group]
    spans.extend(match.span() for match in ANGLE_AUTOLINK.finditer(text))
    return spans


def _delimiter_spans(text: str, marker: str, allowed_lengths: tuple[int, ...]) -> list[tuple[int, int]]:
    """Find paired inline delimiters without interpreting their contents."""
    spans: list[tuple[int, int]] = []
    index = 0
    while index < len(text):
        if text[index] != marker or _is_escaped(text, index):
            index += 1
            continue
        run_end = index + 1
        while run_end < len(text) and text[run_end] == marker:
            run_end += 1
        length = run_end - index
        if length not in allowed_lengths:
            index = run_end
            continue
        delimiter = marker * length
        # CommonMark code spans may cross a physical line. Single-dollar math
        # remains line-bounded; double-dollar math may span lines.
        if marker == "`" or (marker == "$" and length == 2):
            line_end = len(text)
        else:
            line_end = text.find("\n", run_end)
            if line_end < 0:
                line_end = len(text)
        search = run_end
        closing = None
        while search < line_end:
            candidate = text.find(delimiter, search, line_end)
            if candidate < 0:
                break
            left_same = candidate > 0 and text[candidate - 1] == marker
            after = candidate + length
            right_same = after < len(text) and text[after] == marker
            escaped = _is_escaped(text, candidate)
            if not left_same and not right_same and not escaped:
                closing = candidate
                break
            search = candidate + 1
        if closing is None:
            index = run_end
            continue
        end = closing + length
        spans.append((index, end))
        index = end
    return spans


def protected_prose_spans(text: str) -> list[tuple[int, int]]:
    """Return literal/reference spans excluded from Unicode prose fixes."""
    spans = quote_spans(text)
    spans.extend(_delimiter_spans(text, "`", tuple(range(1, 32))))
    spans.extend(_delimiter_spans(text, "$", (1, 2)))
    spans.extend(latex_math_spans(text))
    spans.extend(reference_spans(text))
    if not spans:
        return []
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(start, end) for start, end in merged]


def normalize_prose(text: str) -> tuple[str, list[str]]:
    """Normalize editable prose while leaving quotes, inline code, and math exact."""
    spans = protected_prose_spans(text)
    if not spans:
        return normalize(text)
    output: list[str] = []
    rules: list[str] = []
    cursor = 0
    for start, end in spans:
        cleaned, chunk_rules = normalize(text[cursor:start])
        output.extend((cleaned, text[start:end]))
        for rule in chunk_rules:
            if rule not in rules:
                rules.append(rule)
        cursor = end
    cleaned, chunk_rules = normalize(text[cursor:])
    output.append(cleaned)
    for rule in chunk_rules:
        if rule not in rules:
            rules.append(rule)
    return "".join(output), rules


def particle_hits(text: str, source: str = "") -> list[str]:
    found = []
    for char in CJK_PARTICLES:
        if char in text and char not in source:
            found.append(char)
    return found


def audit(target: str, source: str = "", *, normalize_target: bool = True) -> dict:
    cleaned, rules = normalize(target) if normalize_target else (target, [])
    leaks = unexpected_runs(cleaned, source)
    particles = particle_hits(cleaned, source)
    return {
        "normalized": cleaned,
        "changed": cleaned != target,
        "rules": rules,
        "unexpected": [asdict(run) for run in leaks],
        "particles": particles,
        "ok": not leaks and not particles,
    }


def format_leaks(leaks: list[dict], *, limit: int = 8) -> str:
    bits = []
    for item in leaks[:limit]:
        bits.append(f"{item['script']} '{item['text']}' L{item['line']}:{item['column']}")
    extra = len(leaks) - limit
    if extra > 0:
        bits.append(f"외 {extra}건")
    return ", ".join(bits)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="이질 글자 정규화·감사")
    ap.add_argument("--text", default=None)
    ap.add_argument("--target", default=None)
    ap.add_argument("--source", default=None)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.text is not None:
        target = args.text
    elif args.target:
        target = _read(args.target)
    else:
        print("오류: --text 또는 --target 가 필요합니다.", file=sys.stderr)
        return 2
    source = _read(args.source) if args.source else ""
    report = audit(target, source)
    if args.write and args.target and report["changed"]:
        _write(args.target, report["normalized"])
    if args.json:
        payload = dict(report)
        payload.pop("normalized", None)
        payload["normalized_preview"] = report["normalized"][:400]
        json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        print(
            f"정규화 {len(report['rules'])} · "
            f"새 글자 {len(report['unexpected'])} · "
            f"조사 {len(report['particles'])}"
        )
        if report["unexpected"]:
            print("  새 글자: " + format_leaks(report["unexpected"]))
        if report["particles"]:
            print("  조사: " + ", ".join(report["particles"]))
    return 0 if report["ok"] else 5


if __name__ == "__main__":
    raise SystemExit(main())
