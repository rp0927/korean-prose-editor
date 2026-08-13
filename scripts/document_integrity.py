#!/usr/bin/env python3
"""Scan a document for leftover blanks and flipped judgments.

These checks are document-level signals, not a proof of meaning.  They cover
the deterministic subset of a completeness review and of stance oscillation
inside one file.  Findings are classified as ``fail`` only when a leftover
blank appears in the result but not in the source.

Usage:
  python3 document_integrity.py TEXT [--before BASE] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Iterable, Optional

PLACEHOLDER_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"(?<![A-Za-z0-9_])TBD(?![A-Za-z0-9_])", "TBD"),
    (r"(?<![A-Za-z0-9_])TODO(?![A-Za-z0-9_])", "TODO"),
    (r"(?<![A-Za-z0-9_])FIXME(?![A-Za-z0-9_])", "FIXME"),
    (r"(?<![A-Za-z0-9_])XXX(?![A-Za-z0-9_])", "XXX"),
    (r"_{3,}", "빈칸"),
    (r"\(\s*확인 필요\s*\)", "확인 필요"),
    (r"\(\s*체크\s*\)", "체크"),
    (r"\(\s*미정\s*\)", "미정"),
    (r"\[\s*작성\s*\]", "작성"),
    (r"□{2,}", "빈 칸"),
)

HEADING_RE = re.compile(r"^(#{1,6})\s+\S")
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
SENTENCE_SPLIT = re.compile(r"(?<=[.!?。…])\s+|\n+")
TOKEN_RE = re.compile(r"[가-힣]{2,}")
PARTICLE_RE = re.compile(r"(은|는|이|가|을|를|의|에|도|만|와|과|으로|로)$")
CONTRAST_RE = re.compile(r"아니라|아닌|대신|반면|그러나|하지만|거나")

POLES: tuple[dict[str, object], ...] = (
    {
        "id": "obligation",
        "label": "필수/선택",
        "a": ("필수", "의무", "반드시", "해야 한다", "하여야"),
        "b": ("선택", "임의", "해도 된다", "하지 않아도", "자율"),
    },
    {
        "id": "permission",
        "label": "금지/허용",
        "a": ("금지", "불가", "안 된다", "해서는 안", "허용하지"),
        "b": ("허용", "가능하다", "해도 좋다"),
    },
    {
        "id": "direction",
        "label": "증가/감소",
        "a": ("증가", "확대", "상승", "늘었다", "늘어"),
        "b": ("감소", "축소", "하락", "줄었다", "줄어"),
    },
    {
        "id": "certainty",
        "label": "확정/미정",
        "a": ("확정됐다", "확정되었", "결정됐다", "결정되었"),
        "b": ("미정", "미확정", "아직 결정되지"),
    },
)

STOPWORDS = {
    "그리고",
    "그러나",
    "하지만",
    "그래서",
    "따라서",
    "또는",
    "이것",
    "그것",
    "저것",
    "해당",
    "이번",
    "다음",
    "우리",
    "통해",
    "대한",
    "위한",
    "관한",
    "있는",
    "없는",
    "하는",
    "되는",
    "이다",
    "한다",
    "했다",
    "합니다",
    "했습니다",
    "것이다",
    "관련",
    "경우",
    "내용",
    "부분",
    "사항",
    "이상",
    "이하",
    "때문",
}
for _group in POLES:
    STOPWORDS.update(_group["a"])  # type: ignore[arg-type]
    STOPWORDS.update(_group["b"])  # type: ignore[arg-type]
STOPWORDS = frozenset(STOPWORDS)


def _excerpt(text: str, start: int, end: int, width: int = 48) -> str:
    left = max(0, start - 8)
    right = min(len(text), end + width)
    snippet = text[left:right].replace("\n", " ").strip()
    return snippet if len(snippet) <= 72 else snippet[:69] + "…"


def _sentences(text: str) -> list[str]:
    parts = [part.strip() for part in SENTENCE_SPLIT.split(text) if part.strip()]
    return parts


def _tokens(sentence: str) -> set[str]:
    tokens = set()
    for token in TOKEN_RE.findall(sentence):
        stripped = PARTICLE_RE.sub("", token)
        if stripped and stripped not in STOPWORDS and len(stripped) >= 2:
            tokens.add(stripped)
    return tokens


def _pole_hits(sentence: str, cues: Iterable[str]) -> list[str]:
    hits = []
    for cue in cues:
        if cue in sentence:
            hits.append(cue)
    return hits


def _same_sentence_contrast(sentence: str, a_hits: list[str], b_hits: list[str]) -> bool:
    if not a_hits or not b_hits:
        return False
    first_a = min(sentence.find(hit) for hit in a_hits if hit in sentence)
    first_b = min(sentence.find(hit) for hit in b_hits if hit in sentence)
    if first_a < 0 or first_b < 0:
        return False
    lo, hi = sorted((first_a, first_b))
    return bool(CONTRAST_RE.search(sentence[lo:hi + 1]))


def scan_placeholders(text: str) -> list[dict]:
    findings = []
    for pattern, label in PLACEHOLDER_PATTERNS:
        for match in re.finditer(pattern, text):
            findings.append(
                {
                    "id": "C-placeholder",
                    "label": label,
                    "severity": "fail",
                    "start": match.start(),
                    "excerpt": _excerpt(text, match.start(), match.end()),
                }
            )
    return findings


def scan_empty_headings(text: str) -> list[dict]:
    findings = []
    in_fence = False
    fence_mark = ""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        fence = FENCE_RE.match(line)
        if fence:
            mark = fence.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_mark = mark
            elif mark == fence_mark:
                in_fence = False
                fence_mark = ""
            continue
        if in_fence or not HEADING_RE.match(line):
            continue
        following = [item for item in lines[index + 1 :] if item.strip()]
        if not following or HEADING_RE.match(following[0]):
            findings.append(
                {
                    "id": "C-empty-heading",
                    "label": line.strip(),
                    "severity": "warn",
                    "excerpt": line.strip(),
                }
            )
    return findings


def scan_structure(text: str, structure: Optional[Iterable[str]]) -> list[dict]:
    if not structure:
        return []
    if len(_sentences(text)) < 4:
        return []
    blob = text
    findings = []
    for item in structure:
        cues = [part.strip() for part in re.split(r"[·,/]", str(item)) if part.strip()]
        if not cues:
            continue
        if any(cue in blob for cue in cues):
            continue
        findings.append(
            {
                "id": "C-structure",
                "label": str(item),
                "severity": "warn",
                "excerpt": f"목적 골격 단서 없음: {item}",
            }
        )
    return findings


def scan_oscillation(text: str) -> list[dict]:
    sentences = _sentences(text)
    findings = []
    seen: set[tuple[str, str]] = set()
    for group in POLES:
        a_cues = tuple(group["a"])  # type: ignore[arg-type]
        b_cues = tuple(group["b"])  # type: ignore[arg-type]
        a_rows = []
        b_rows = []
        for index, sentence in enumerate(sentences, 1):
            a_hits = _pole_hits(sentence, a_cues)
            b_hits = _pole_hits(sentence, b_cues)
            if a_hits and b_hits and _same_sentence_contrast(sentence, a_hits, b_hits):
                continue
            if a_hits:
                a_rows.append((index, sentence, a_hits, _tokens(sentence)))
            if b_hits:
                b_rows.append((index, sentence, b_hits, _tokens(sentence)))
        for a_index, a_sentence, a_hits, a_tokens in a_rows:
            for b_index, b_sentence, b_hits, b_tokens in b_rows:
                if a_index == b_index:
                    continue
                shared = sorted(a_tokens & b_tokens)
                if not shared:
                    continue
                topic = shared[0]
                key = (str(group["id"]), topic)
                if key in seen:
                    continue
                seen.add(key)
                findings.append(
                    {
                        "id": f"O-{group['id']}",
                        "label": str(group["label"]),
                        "severity": "warn",
                        "topic": topic,
                        "pole_a": a_hits[0],
                        "pole_b": b_hits[0],
                        "sentences": [a_index, b_index],
                        "excerpt": f"{a_sentence} / {b_sentence}",
                    }
                )
    return findings


def _mark_introduced(findings: list[dict], baseline: Optional[str]) -> list[dict]:
    if baseline is None:
        for item in findings:
            item["introduced"] = False
        return findings
    for item in findings:
        marker = item.get("label") or ""
        item["introduced"] = bool(marker) and marker not in baseline
        if item["id"] == "C-placeholder" and not item["introduced"]:
            item["severity"] = "warn"
    return findings


def scan_text(
    text: str,
    *,
    baseline: Optional[str] = None,
    structure: Optional[Iterable[str]] = None,
) -> dict:
    completeness = []
    completeness.extend(scan_placeholders(text))
    completeness.extend(scan_empty_headings(text))
    completeness.extend(scan_structure(text, structure))
    oscillation = scan_oscillation(text)
    _mark_introduced(completeness, baseline)
    _mark_introduced(oscillation, baseline)
    fail = any(item.get("severity") == "fail" for item in completeness)
    warn = any(item.get("severity") == "warn" for item in completeness + oscillation)
    return {
        "completeness": completeness,
        "oscillation": oscillation,
        "fail": fail,
        "warn": warn or (bool(completeness or oscillation) and not fail),
        "counts": {
            "completeness": len(completeness),
            "oscillation": len(oscillation),
            "placeholders": sum(1 for item in completeness if item["id"] == "C-placeholder"),
        },
    }


def render_report(report: dict) -> str:
    lines = ["=== 문서 완전성·입장 검사 ==="]
    if report.get("fail"):
        prefix = "실패"
    elif report.get("warn"):
        prefix = "주의"
    else:
        prefix = "통과"
    counts = report.get("counts") or {}
    lines.append(
        f"[{prefix}] 완전성 {counts.get('completeness', 0)}건 · "
        f"왔다갔다 {counts.get('oscillation', 0)}건"
    )
    for item in (report.get("completeness") or [])[:8]:
        origin = "신규" if item.get("introduced") else "원문"
        lines.append(f"  {item['id']} ({origin}): {item.get('excerpt')}")
    for item in (report.get("oscillation") or [])[:8]:
        lines.append(
            f"  {item['id']} [{item.get('topic')}]: "
            f"{item.get('pole_a')} ↔ {item.get('pole_b')}"
        )
    return "\n".join(lines)


def write_report(path: str, report: dict) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="완전성·입장 번복 검사")
    parser.add_argument("text", help="검사할 텍스트 파일")
    parser.add_argument("--before", default=None, help="원문 파일")
    parser.add_argument("--json", dest="as_json", action="store_true")
    args = parser.parse_args(argv)
    if not os.path.isfile(args.text):
        print(f"오류: 입력 파일이 없습니다 — {args.text}", file=sys.stderr)
        return 2
    with open(args.text, encoding="utf-8") as handle:
        text = handle.read()
    baseline = None
    if args.before:
        if not os.path.isfile(args.before):
            print(f"오류: 원문 파일이 없습니다 — {args.before}", file=sys.stderr)
            return 2
        with open(args.before, encoding="utf-8") as handle:
            baseline = handle.read()
    report = scan_text(text, baseline=baseline)
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_report(report))
    return 1 if report["fail"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
