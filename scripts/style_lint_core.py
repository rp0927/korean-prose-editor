#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
style_lint_core.py — 문체 패턴 레지스트리 로딩과 줄 단위 매칭 공용 모듈.

detect/scan/generate가 import하여 같은 매칭 로직을 공유한다. 차단 게이트와
빈도 베이스라인은 한 구현을 사용해 결과 차이를 줄인다.

SSOT: ../references/style-pattern-registry.json
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REGISTRY = os.path.join(HERE, "..", "references", "style-pattern-registry.json")
FENCE_OPEN = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
FENCE_CLOSE = re.compile(r"^[ \t]{0,3}([`~]+)[ \t]*$")


def load_raw(path=None):
    """레지스트리 JSON 원본 dict 반환."""
    with open(path or DEFAULT_REGISTRY, "r", encoding="utf-8") as f:
        return json.load(f)


def load_registry(path=None):
    """레지스트리에서 컴파일된 패턴 목록을 만든다."""
    data = load_raw(path)
    patterns = []
    for t in data.get("patterns", []):
        flags = re.IGNORECASE if "i" in (t.get("flags") or "") else 0
        try:
            pat = re.compile(t["pattern"], flags)
        except re.error as e:
            raise SystemExit("[error] 잘못된 정규식 (%s): %s" % (t.get("id"), e))
        exc = t.get("exclude") or ""
        allow = t.get("allow") or ""
        patterns.append({
            "id": t["id"],
            "category": t.get("category", ""),
            "severity": t.get("severity", "MONITOR").upper(),
            "re": pat,
            "exclude_re": re.compile(exc) if exc else None,
            "allow_re": re.compile(allow, flags) if allow else None,
            "message": t.get("message", ""),
            "replacements": t.get("replacements", []),
        })
    return patterns


def iter_body_lines(lines):
    """백틱·물결표 코드 펜스 내부를 제외하고 ``(lineno, line)``을 낸다."""
    active_fence = None
    for ln, raw in enumerate(lines, start=1):
        line = raw.rstrip("\r\n")
        if active_fence is None:
            opening = FENCE_OPEN.match(line)
            if opening:
                marker = opening.group(1)
                active_fence = (marker[0], len(marker))
                continue
            yield ln, line
            continue

        closing = FENCE_CLOSE.match(line)
        if closing:
            marker = closing.group(1)
            if (
                marker[0] == active_fence[0]
                and len(marker) >= active_fence[1]
                and len(set(marker)) == 1
            ):
                active_fence = None


def scan_lines(lines, patterns):
    """줄-단위 + 코드펜스 + per-tic exclude 매칭. findings 리스트 반환 (단일 진실 로직)."""
    findings = []
    for ln, line in iter_body_lines(lines):
        for t in patterns:
            if t["exclude_re"] is not None and t["exclude_re"].search(line):
                continue
            matches = list(t["re"].finditer(line))
            if t["allow_re"] is not None and matches:
                allowed = list(t["allow_re"].finditer(line))
                matches = [
                    match for match in matches
                    if not any(a.start() <= match.end() and match.start() <= a.end() for a in allowed)
                ]
            if matches:
                findings.append({
                    "id": t["id"],
                    "severity": t["severity"],
                    "category": t["category"],
                    "line": ln,
                    "text": line.strip()[:160],
                    "message": t["message"],
                    "replacements": t["replacements"],
                })
    return findings


def scan_file(path, patterns):
    """파일 경로를 읽어 scan_lines 적용."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().split("\n")
    return scan_lines(lines, patterns)
