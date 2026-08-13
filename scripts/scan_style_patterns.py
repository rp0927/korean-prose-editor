#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scan_style_patterns.py — 산출물 코퍼스를 스캔해
① 레지스트리 패턴의 코퍼스 빈도와
② 아직 레지스트리에 없는 고빈도 '의심 어구'(승격 큐)를 surfacing.

매칭은 style_lint_core에서 탐지기와 같은 로직을 공유한다.

사용:
  python3 scan_style_patterns.py <dir|file> [--registry PATH] [--top 20] [--json]
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_lint_core as core  # noqa: E402

# 레지스트리에 아직 없는, 빈도형 boilerplate 의심 어구 (사람 검토용 후보)
SUSPECTS = {
    "시사점": r"시사점",
    "함의": r"함의",
    "바탕으로": r"바탕으로",
    "에 가깝다": r"에 가깝다",
    "로 읽힌다": r"로 읽힌다",
    "방향을 취한다": r"방향을 취한다",
    "활용하다": r"활용(하다|한다|하여|해)",
    "기반으로": r"기반으로",
}


def iter_files(target):
    if os.path.isfile(target):
        yield target
        return
    for root, _dirs, files in os.walk(target):
        for fn in files:
            if fn.endswith((".md", ".html")):
                yield os.path.join(root, fn)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--registry", default=None)
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.target):
        sys.stderr.write("[error] 경로 없음: %s\n" % args.target)
        sys.exit(2)

    patterns = core.load_registry(args.registry)
    suspect_re = {k: re.compile(v) for k, v in SUSPECTS.items()}

    reg_counts = {t["id"]: 0 for t in patterns}
    suspect_counts = {k: 0 for k in SUSPECTS}
    nfiles = 0

    for path in iter_files(args.target):
        nfiles += 1
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                lines = fh.read().split("\n")
        except OSError:
            continue
        # 디텍터와 동일한 줄-단위 + 코드펜스 + per-tic exclude (core 공유)
        for finding in core.scan_lines(lines, patterns):
            reg_counts[finding["id"]] += 1
        # 의심 어구는 코드펜스만 제외(레지스트리 미등재라 exclude 없음)
        for _ln, line in core.iter_body_lines(lines):
            for k, rx in suspect_re.items():
                if rx.search(line):
                    suspect_counts[k] += 1

    registered = sorted(
        [(t["id"], t["severity"], reg_counts[t["id"]]) for t in patterns],
        key=lambda x: -x[2])
    suggested = sorted(suspect_counts.items(), key=lambda x: -x[1])[: args.top]

    if args.json:
        import json
        print(json.dumps({
            "files_scanned": nfiles,
            "registered": [{"id": t, "severity": s, "count": c} for t, s, c in registered],
            "suggested": [{"phrase": k, "count": c} for k, c in suggested],
        }, ensure_ascii=False, indent=2))
        return

    print("=== 한국어 문체 패턴 코퍼스 스캔 — %s (%d 파일) ===" % (args.target, nfiles))
    print("\n[등재 룰 빈도 — 드리프트 베이스라인]")
    for tid, sev, c in registered:
        print("  %-22s %-8s %6d" % (tid, sev, c))
    print("\n[의심 어구 — suggested(검토 후 레지스트리 승격 판단)]")
    for k, c in suggested:
        print("  %-22s %6d" % (k, c))
    print("\n승격 절차: 검토 → style-pattern-registry.json 추가 → 테스트 추가 → 회피 규칙 재생성")


if __name__ == "__main__":
    main()
