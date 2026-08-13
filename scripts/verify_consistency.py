#!/usr/bin/env python3
"""Check document-level consistency and source facts after copyediting.

The consistency checks cover sentence endings and spelling variants.  When a
baseline is supplied, a separate preservation check protects numbers, URLs,
English identifiers, direct quotations, inline code, and math expressions.
Preservation failures remain fatal even with ``--warn-only``.

Exit codes:
  0  no issue, or only consistency warnings with --warn-only
  1  consistency issue or protected source token changed
  2  invalid input or before/after sentence-count mismatch
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import segment as segment_module  # noqa: E402
import script_guard as script_guard_module  # noqa: E402


STYLES = ("합니다체", "해요체", "한다체")
ENDING_DECORATION = re.compile(r"[\s.?!…。\"'“”‘’」』）)\]\}*~_]+$")
ENGLISH_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-_.][A-Za-z0-9]+)*\.?")
KOREAN_NUMBER_UNITS = (
    "킬로그램",
    "킬로미터",
    "센티미터",
    "밀리미터",
    "밀리리터",
    "킬로와트",
    "퍼센트포인트",
    "퍼센트",
    "메가바이트",
    "기가바이트",
    "테라바이트",
    "마이크로초",
    "밀리초",
    "개월",
    "헤르츠",
    "그램",
    "미터",
    "리터",
    "와트",
    "볼트",
    "암페어",
    "달러",
    "유로",
    "시간",
    "주일",
    "퍼밀",
    "조",
    "억",
    "만",
    "천",
    "백",
    "원",
    "명",
    "개",
    "건",
    "회",
    "년",
    "월",
    "일",
    "분",
    "초",
    "톤",
    "도",
    "평",
    "배",
    "쪽",
    "층",
    "호",
    "주",
)
KOREAN_UNIT_PATTERN = "|".join(
    sorted((re.escape(unit) for unit in KOREAN_NUMBER_UNITS), key=len, reverse=True)
)
KOREAN_SPOKEN_UNITS = tuple(
    unit for unit in KOREAN_NUMBER_UNITS if unit not in {"조", "억", "만", "천", "백"}
)
KOREAN_SPOKEN_UNIT_PATTERN = "|".join(
    sorted((re.escape(unit) for unit in KOREAN_SPOKEN_UNITS), key=len, reverse=True)
)
CURRENCY_PATTERN = r"[$€£¥₩₹₽¢]"
LATIN_UNIT_PATTERN = r"[A-Za-zµμ°][A-Za-z0-9µμ°²³%/^*·-]*"
SPACED_LATIN_UNIT_PATTERN = (
    r"(?:kg|g|mg|µg|ug|km|m|cm|mm|µm|um|nm|mi|yd|ft|in|lb|oz|"
    r"l|ml|s|ms|µs|us|min|h|hz|khz|mhz|ghz|w|kw|mw|v|a|ma|"
    r"kb|mb|gb|tb|kib|mib|gib|tib|db|dpi|ppi|rpm|fps|bp|bps|pp|"
    r"percent|percentage|kbps|mbps|gbps)"
)
ARABIC_NUMBER_PATTERN = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
NUMBER_UNIT_PATTERN = (
    rf"(?:{LATIN_UNIT_PATTERN}|\s*(?:%|{KOREAN_UNIT_PATTERN})|"
    rf"\s+{SPACED_LATIN_UNIT_PATTERN})"
)
ARABIC_ATOM_PATTERN = rf"{ARABIC_NUMBER_PATTERN}(?:{NUMBER_UNIT_PATTERN}){{0,3}}"
NUMBER_RELATION_PATTERN = r"(?:/|:|\+|-|‐|‑|‒|–|—|−|×|=|<=|>=|<|>|≤|≥)"
NUMBER_PREFIX_PATTERN = rf"(?:(?:영하|영상)\s*|(?:{CURRENCY_PATTERN}\s*)?[-+]?\s*)"
ARABIC_NUMBER_EXPRESSION_TOKEN = re.compile(
    rf"(?<![A-Za-z0-9])(?:"
    rf"{NUMBER_PREFIX_PATTERN}{ARABIC_ATOM_PATTERN}"
    rf"(?:\s*{NUMBER_RELATION_PATTERN}\s*{ARABIC_ATOM_PATTERN})+"
    rf"|{NUMBER_PREFIX_PATTERN}{ARABIC_ATOM_PATTERN}"
    rf")",
    re.IGNORECASE,
)
KOREAN_NUMERAL_PATTERN = r"[영공일이삼사오육칠팔구십백천만억조]+"
NATIVE_KOREAN_NUMERALS = (
    "여덟", "일곱", "여섯", "다섯", "스무", "서른", "마흔",
    "예순", "일흔", "여든", "아흔", "아홉", "열", "쉰",
    "한", "두", "세", "네",
)
NATIVE_ONES_PATTERN = r"(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉)"
NATIVE_TENS_PATTERN = r"(?:스물|서른|마흔|쉰|예순|일흔|여든|아흔)"
NATIVE_KOREAN_PATTERN = rf"(?:{NATIVE_TENS_PATTERN}{NATIVE_ONES_PATTERN}?|스무|{NATIVE_ONES_PATTERN}|열)"
MIXED_KOREAN_PATTERN = rf"(?:{KOREAN_NUMERAL_PATTERN}(?:{NATIVE_ONES_PATTERN})?)"
KOREAN_NUMBER_SUFFIX_PATTERN = (
    r"(?:이다|이고|이며|이라|라고|이었다|였다|입니다|"
    r"은|는|이|가|을|를|의|에|도|만|와|과|로|으로|부터|까지|보다|마다|다|요)?"
)
KOREAN_NUMBER_EXPRESSION_CANDIDATE = re.compile(
    rf"(?<![가-힣A-Za-z0-9])"
    rf"(?:(?:영하|영상)\s+)?"
    rf"(?P<numeral>{MIXED_KOREAN_PATTERN}|{NATIVE_KOREAN_PATTERN})"
    rf"\s+(?P<unit>%|{KOREAN_SPOKEN_UNIT_PATTERN})"
    rf"(?={KOREAN_NUMBER_SUFFIX_PATTERN}(?:[^가-힣]|$))"
)
NUMBER_DASHES = str.maketrans({character: "-" for character in "‐‑‒–—−"})
QUOTE_FINAL_PERIODS = (".", "。", "．", "｡")
FENCE_OPEN = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
FENCE_CLOSE = re.compile(r"^[ \t]{0,3}([`~]+)[ \t]*$")
PRESERVED_KINDS = (
    "number",
    "url",
    "mailto",
    "email",
    "link-destination",
    "reference-label",
    "generic-autolink",
    "path",
    "handle",
    "phone",
    "english",
    "quotation",
    "inline-code",
    "math",
    "script-run",
)


def ending_style(core):
    """Classify a sentence as 합니다체, 해요체, 한다체, or 기타."""
    ending = ENDING_DECORATION.sub("", core.strip())
    if not ending:
        return "기타"
    if ending.endswith(("니다", "니까")):
        return "합니다체"
    if ending.endswith(("요", "죠")):
        return "해요체"
    if ending.endswith("다"):
        return "한다체"
    return "기타"


def prose_cores(text):
    """Return editable sentence bodies in document order."""
    return [
        record["core"]
        for record in segment_module.segment(text)
        if record.get("kind") == "prose"
    ]


def _load_before(path):
    with open(path, "r", encoding="utf-8") as handle:
        raw = handle.read()
    if path.lower().endswith(".json"):
        try:
            payload = json.loads(raw)
            records = payload.get("segments")
            if isinstance(records, list):
                cores = [
                    record["core"]
                    for record in records
                    if isinstance(record, dict) and record.get("kind") == "prose"
                ]
                return cores, segment_module.reconstruct(records)
        except (json.JSONDecodeError, KeyError, TypeError):
            pass
    return prose_cores(raw), raw


def cores_from_before(path):
    """Load prose cores from a text file or a segment manifest."""
    return _load_before(path)[0]


def check_endings(after_cores, before_cores=None, target=None, max_examples=8):
    """Return the distribution and any newly introduced ending-style drift."""
    observed = [ending_style(core) for core in after_cores]
    counts = {style: observed.count(style) for style in STYLES}
    classified = sum(counts.values())
    dominant = target
    if dominant is None and classified:
        dominant = max(STYLES, key=lambda style: counts[style])

    minority = [
        (core, style)
        for core, style in zip(after_cores, observed)
        if dominant and style in STYLES and style != dominant
    ]
    introduced = []
    if before_cores is not None and len(before_cores) == len(after_cores) and dominant:
        previous = [ending_style(core) for core in before_cores]
        for index, (old_style, new_style) in enumerate(zip(previous, observed), 1):
            if new_style in STYLES and new_style != dominant and new_style != old_style:
                introduced.append((index, old_style, new_style))

    mixed = sum(count > 0 for count in counts.values()) > 1
    issue = bool(introduced) if before_cores is not None else bool(minority and mixed)
    report = {
        "issue": issue,
        "dominant": dominant,
        "counts": counts,
        "classified": classified,
        "mixed": mixed,
    }
    report["minority_total"] = len(minority)
    report["minority"] = minority[:max_examples]
    report["introduced_total"] = len(introduced)
    report["introduced"] = introduced[:max_examples]
    return report


def load_variant_groups(path):
    """Load arrays of interchangeable Korean spellings; invalid files yield none."""
    if not path or not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return []
    groups = payload.get("groups", []) if isinstance(payload, dict) else []
    return [
        group
        for group in groups
        if isinstance(group, list)
        and len(group) >= 2
        and all(isinstance(item, str) and item for item in group)
    ]


def english_surfaces(text, min_len=3):
    """Map lowercase English keys to the exact forms found in the text."""
    surfaces = {}
    for match in ENGLISH_WORD.finditer(text):
        token = match.group(0).rstrip(".")
        if len(token) < min_len:
            continue
        key = token.lower()
        bucket = surfaces.setdefault(key, {})
        bucket[token] = bucket.get(token, 0) + 1
    return surfaces


def check_terms(
    after_text,
    before_text=None,
    variant_groups=None,
    do_english=True,
    english_min_len=3,
    max_examples=8,
):
    """Find English casing drift and simultaneous Korean spelling variants."""
    english_issues = []
    korean_issues = []
    groups = variant_groups or []

    if do_english:
        current = english_surfaces(after_text, english_min_len)
        baseline = english_surfaces(before_text, english_min_len) if before_text is not None else None
        for key, forms in current.items():
            if len(forms) < 2:
                continue
            if baseline is not None and set(forms).issubset(set(baseline.get(key, {}))):
                continue
            english_issues.append((key, forms))

    for group in groups:
        current_forms = [form for form in group if form in after_text]
        if len(current_forms) < 2:
            continue
        if before_text is not None:
            old_forms = [form for form in group if form in before_text]
            if set(current_forms).issubset(set(old_forms)):
                continue
        korean_issues.append((group[0], current_forms))

    return {
        "english": english_issues[:max_examples],
        "english_total": len(english_issues),
        "korean": korean_issues[:max_examples],
        "korean_total": len(korean_issues),
        "issue": bool(english_issues or korean_issues),
    }


def _reference_tokens(text):
    spans_by_kind = script_guard_module.reference_token_spans(text)
    return {
        kind: [text[start:end] for start, end in spans]
        for kind, spans in spans_by_kind.items()
    }


def _reference_spans(text):
    return [
        span
        for spans in script_guard_module.reference_token_spans(text).values()
        for span in spans
    ]


def _mask_spans(text, spans):
    masked = list(text)
    for start, end in spans:
        for position in range(start, end):
            if masked[position] not in "\r\n":
                masked[position] = " "
    return "".join(masked)


def _without_references(text):
    return _mask_spans(text, _reference_spans(text))


def _number_tokens(text):
    tokens_with_positions = []
    ordinal = 0
    normalized_text = unicodedata.normalize("NFKC", text)
    visible = _without_references(normalized_text)
    for match in ARABIC_NUMBER_EXPRESSION_TOKEN.finditer(visible):
        normalized = unicodedata.normalize("NFKC", match.group(0))
        normalized = re.sub(r"[\s,]", "", normalized)
        normalized = normalized.translate(NUMBER_DASHES)
        normalized = normalized.upper()
        magnitude_currency = re.fullmatch(
            rf"(?P<value>{CURRENCY_PATTERN}?[-+]?{ARABIC_NUMBER_PATTERN})"
            rf"(?P<magnitude>조|억|만|천|백)"
            rf"(?P<currency>원|달러|유로)",
            normalized,
        )
        if magnitude_currency:
            primary = (
                magnitude_currency.group("value")
                + magnitude_currency.group("magnitude")
            )
            unit_chain = (
                "UNIT:"
                + magnitude_currency.group("magnitude")
                + "/"
                + magnitude_currency.group("currency")
            )
            tokens_with_positions.append((match.start(), ordinal, primary))
            ordinal += 1
            tokens_with_positions.append((match.start(), ordinal, unit_chain))
            ordinal += 1
        else:
            tokens_with_positions.append((match.start(), ordinal, normalized))
            ordinal += 1
    for match in KOREAN_NUMBER_EXPRESSION_CANDIDATE.finditer(visible):
        normalized = re.sub(r"\s", "", match.group(0))
        tokens_with_positions.append((match.start(), ordinal, normalized))
        ordinal += 1
    return [token for _position, _ordinal, token in sorted(tokens_with_positions)]


def _protected_english_tokens(text):
    tokens = []
    normalized_text = unicodedata.normalize("NFKC", text)
    for match in ENGLISH_WORD.finditer(_without_references(normalized_text)):
        token = unicodedata.normalize("NFKC", match.group(0)).rstrip(".")
        has_internal_capital = any(character.isupper() for character in token[1:])
        is_abbreviation = len(token) >= 2 and token.replace(".", "").isupper()
        starts_with_capital = len(token) >= 2 and token[0].isupper()
        has_identifier_mark = any(character.isdigit() or character in "-_" for character in token)
        if starts_with_capital or has_internal_capital or is_abbreviation or has_identifier_mark:
            if re.fullmatch(r"(?:[A-Za-z]\.)+[A-Za-z]?", token + ("" if token.endswith(".") else ".")):
                token = token.replace(".", "")
            tokens.append(token)
    return tokens


def _quotation_tokens(text):
    """Extract exact quote bodies, ignoring only an optional final period.

    The surrounding quote glyph may change during copyediting.  Whitespace and
    punctuation inside the quotation remain source material, so they are not
    collapsed or stripped.
    """
    tokens = []
    for start, end in script_guard_module.quote_spans(text):
        content = text[start + 1 : end - 1]
        if content.endswith(QUOTE_FINAL_PERIODS):
            content = content[:-1]
        tokens.append(content)
    return tokens


def _masked(text):
    """Replace visible characters with spaces while preserving line layout."""
    return "".join(character if character in "\r\n" else " " for character in text)


def _without_fenced_blocks(text):
    """Mask Markdown backtick and tilde fenced blocks without changing offsets."""
    visible = []
    active = None
    for raw_line in text.splitlines(keepends=True):
        body = raw_line.rstrip("\r\n")
        if active is None:
            opening = FENCE_OPEN.match(body)
            if opening:
                marker = opening.group(1)
                active = (marker[0], len(marker))
                visible.append(_masked(raw_line))
                continue
            visible.append(raw_line)
            continue

        closing = FENCE_CLOSE.match(body)
        if closing:
            marker = closing.group(1)
            if marker[0] == active[0] and len(marker) >= active[1] and len(set(marker)) == 1:
                active = None
        visible.append(_masked(raw_line))
    return "".join(visible)


def _inline_code_data(text):
    """Return exact inline-code spans and a same-length version with them masked."""
    visible = _without_fenced_blocks(text)
    masked = list(visible)
    tokens = []
    index = 0
    while index < len(visible):
        if visible[index] != "`":
            index += 1
            continue

        run_end = index + 1
        while run_end < len(visible) and visible[run_end] == "`":
            run_end += 1
        delimiter = visible[index:run_end]
        line_end = len(visible)

        search_at = run_end
        closing_at = None
        while search_at < line_end:
            candidate = visible.find(delimiter, search_at, line_end)
            if candidate < 0:
                break
            left_is_tick = candidate > 0 and visible[candidate - 1] == "`"
            right_index = candidate + len(delimiter)
            right_is_tick = right_index < len(visible) and visible[right_index] == "`"
            if not left_is_tick and not right_is_tick:
                closing_at = candidate
                break
            search_at = candidate + 1

        if closing_at is None:
            index = run_end
            continue

        token_end = closing_at + len(delimiter)
        tokens.append(visible[index:token_end])
        for position in range(index, token_end):
            if masked[position] not in "\r\n":
                masked[position] = " "
        index = token_end
    return tokens, "".join(masked)


def _inline_code_tokens(text):
    return _inline_code_data(text)[0]


def _is_escaped(text, index):
    backslashes = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        backslashes += 1
        cursor -= 1
    return backslashes % 2 == 1


def _math_tokens(text):
    """Extract exact ``$...$`` and ``$$...$$`` expressions outside code."""
    _code_tokens, visible = _inline_code_data(text)
    tokens = []
    index = 0
    while index < len(visible):
        if visible[index] != "$" or _is_escaped(visible, index):
            index += 1
            continue

        run_end = index + 1
        while run_end < len(visible) and visible[run_end] == "$":
            run_end += 1
        run_length = run_end - index
        if run_length not in (1, 2):
            index = run_end
            continue

        delimiter = "$" * run_length
        search_at = run_end
        closing_at = None
        while search_at < len(visible):
            if run_length == 1 and visible[search_at] in "\r\n":
                break
            candidate = visible.find(delimiter, search_at)
            if candidate < 0:
                break
            if run_length == 1:
                newline = min(
                    (position for position in (
                        visible.find("\r", search_at),
                        visible.find("\n", search_at),
                    ) if position >= 0),
                    default=len(visible),
                )
                if candidate >= newline:
                    break
            left_is_dollar = candidate > 0 and visible[candidate - 1] == "$"
            right_index = candidate + run_length
            right_is_dollar = right_index < len(visible) and visible[right_index] == "$"
            if (
                not _is_escaped(visible, candidate)
                and not left_is_dollar
                and not right_is_dollar
            ):
                closing_at = candidate
                break
            search_at = candidate + 1

        if closing_at is None:
            index = run_end
            continue
        token_end = closing_at + run_length
        tokens.append(visible[index:token_end])
        index = token_end
    tokens.extend(
        text[start:end] for start, end in script_guard_module.latex_math_spans(visible)
    )
    return tokens


def _script_run_tokens(text):
    """Return exact existing non-Latin script runs in document order."""
    return [(run.script, run.text) for run in script_guard_module.script_runs(text)]


def _protected_inventory(text):
    references = _reference_tokens(text)
    return {
        "number": Counter(_number_tokens(text)),
        **{kind: Counter(tokens) for kind, tokens in references.items()},
        "english": Counter(_protected_english_tokens(text)),
        "quotation": Counter(_quotation_tokens(text)),
        "inline-code": Counter(_inline_code_tokens(text)),
        "math": Counter(_math_tokens(text)),
        "script-run": Counter(_script_run_tokens(text)),
    }


def _protected_sequences(text):
    references = _reference_tokens(text)
    return {
        "number": _number_tokens(text),
        **references,
        "english": _protected_english_tokens(text),
        "quotation": _quotation_tokens(text),
        "inline-code": _inline_code_tokens(text),
        "math": _math_tokens(text),
        "script-run": _script_run_tokens(text),
    }


def check_preserved(
    before: str,
    after: str,
    *,
    allow_script_change: bool = False,
) -> list[dict]:
    """Return protected-token count or order differences; empty means pass.

    Surrounding quote style and an optional final period inside a quotation do
    not affect the token inventory.  All other quote content, inline code, math,
    numeric values, identifiers, and URLs are compared exactly or by the narrow
    normalizations implemented above.  This is a conservative heuristic, not
    proof that every fact or meaning in the source was kept.
    """
    old_inventory = _protected_inventory(before)
    new_inventory = _protected_inventory(after)
    old_sequences = _protected_sequences(before)
    new_sequences = _protected_sequences(after)
    findings = []
    for kind in PRESERVED_KINDS:
        if kind == "script-run" and allow_script_change:
            continue
        old_counter = old_inventory[kind]
        new_counter = new_inventory[kind]
        for token in sorted(set(old_counter) | set(new_counter)):
            old_count = old_counter[token]
            new_count = new_counter[token]
            if old_count == new_count:
                continue
            findings.append(
                {
                    "kind": kind,
                    "token": token,
                    "before_count": old_count,
                    "after_count": new_count,
                    "count": new_count - old_count,
                }
            )
        if old_counter == new_counter and old_sequences[kind] != new_sequences[kind]:
            findings.append(
                {
                    "kind": f"{kind}-order",
                    "before": old_sequences[kind],
                    "after": new_sequences[kind],
                }
            )
    return findings


def render_report(endings, terms, baseline, preserved=None):
    """Create a compact Korean report and return ``(text, any_issue)``."""
    lines = ["=== 후처리 검증 ==="]
    lines.append("검사 범위: " + ("원문 대비 편집 결과" if baseline else "현재 문서"))

    counts = endings["counts"]
    distribution = " · ".join(f"{style} {counts[style]}" for style in STYLES)
    prefix = "주의" if endings["issue"] else "통과"
    lines.append(
        f"[{prefix}] 종결문체: 우세 {endings['dominant'] or '없음'} · {distribution}"
    )
    if baseline and endings["introduced_total"]:
        for index, old_style, new_style in endings["introduced"]:
            lines.append(f"  문장 {index}: {old_style} → {new_style}")
    elif not baseline:
        for core, style in endings["minority"]:
            excerpt = core if len(core) <= 56 else core[:53] + "…"
            lines.append(f"  {style}: {excerpt}")

    term_prefix = "주의" if terms["issue"] else "통과"
    lines.append(
        f"[{term_prefix}] 용어: 영문 {terms['english_total']}건 · 한글 {terms['korean_total']}건"
    )
    for _key, forms in terms["english"]:
        lines.append("  영문: " + ", ".join(f"{form}×{count}" for form, count in forms.items()))
    for representative, forms in terms["korean"]:
        lines.append(f"  한글: {' / '.join(forms)} · 기준 {representative}")

    preservation_findings = preserved or []
    preservation_prefix = "실패" if preservation_findings else "통과"
    if baseline:
        lines.append(f"[{preservation_prefix}] 보존 항목: 차이 {len(preservation_findings)}건")
        for finding in preservation_findings[:8]:
            if "token" in finding:
                lines.append(
                    f"  {finding['kind']} {finding['token']}: "
                    f"{finding['before_count']} → {finding['after_count']}"
                )
            else:
                lines.append(
                    f"  {finding['kind']}: {finding['before']} → {finding['after']}"
                )

    issue = endings["issue"] or terms["issue"] or bool(preservation_findings)
    lines.append("판정: " + ("검토 필요" if issue else "일관됨"))
    return "\n".join(lines), issue


def main(argv=None):
    parser = argparse.ArgumentParser(description="종결·용어·원문 보존 검증")
    parser.add_argument("final", help="검증할 최종 텍스트")
    parser.add_argument("--before", default=None, help="원문 또는 segments.json")
    parser.add_argument("--style", choices=STYLES, default=None)
    default_variants = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "references",
        "term-variants.json",
    )
    parser.add_argument("--variants", default=default_variants)
    parser.add_argument("--no-english", action="store_true")
    parser.add_argument("--english-min-len", type=int, default=3)
    parser.add_argument("--max-examples", type=int, default=8)
    parser.add_argument("--warn-only", action="store_true")
    parser.add_argument(
        "--allow-script",
        action="store_true",
        help="명시적으로 확인한 비라틴 script-run 차이만 허용",
    )
    parser.add_argument("--json", dest="as_json", action="store_true")
    args = parser.parse_args(argv)

    if not os.path.isfile(args.final):
        print(f"오류: 입력 파일이 없습니다 — {args.final}", file=sys.stderr)
        return 2
    try:
        with open(args.final, "r", encoding="utf-8") as handle:
            after_text = handle.read()
    except OSError as exc:
        print(f"오류: 입력 파일을 읽을 수 없습니다 — {exc}", file=sys.stderr)
        return 2

    after_cores = prose_cores(after_text)
    before_cores = None
    before_text = None
    if args.before:
        if not os.path.isfile(args.before):
            print(f"오류: --before 파일이 없습니다 — {args.before}", file=sys.stderr)
            return 2
        try:
            before_cores, before_text = _load_before(args.before)
        except OSError as exc:
            print(f"오류: --before 파일을 읽을 수 없습니다 — {exc}", file=sys.stderr)
            return 2
        if len(before_cores) != len(after_cores):
            print(
                f"오류: 전·후 문장 수 불일치({len(before_cores)}≠{len(after_cores)}).",
                file=sys.stderr,
            )
            return 2

    endings = check_endings(
        after_cores,
        before_cores,
        target=args.style,
        max_examples=args.max_examples,
    )
    terms = check_terms(
        after_text,
        before_text=before_text,
        variant_groups=load_variant_groups(args.variants),
        do_english=not args.no_english,
        english_min_len=args.english_min_len,
        max_examples=args.max_examples,
    )
    preserved = (
        check_preserved(
            before_text,
            after_text,
            allow_script_change=args.allow_script,
        )
        if before_text is not None
        else []
    )
    soft_issue = endings["issue"] or terms["issue"]
    hard_issue = bool(preserved)

    if args.as_json:
        payload = {
            "endings": endings,
            "terms": terms,
            "preserved": preserved,
            "issue": soft_issue or hard_issue,
            "baseline": before_text is not None,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        report, _issue = render_report(
            endings,
            terms,
            before_text is not None,
            preserved=preserved,
        )
        print(report)

    if hard_issue:
        return 1
    if soft_issue and not args.warn_only:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
