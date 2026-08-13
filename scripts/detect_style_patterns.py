#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
detect_style_patterns.py — 레지스트리 기반 한국어 문체 패턴 탐지기.

매칭 로직은 style_lint_core에서 공유한다.

사용:
  python3 detect_style_patterns.py <file.md|html> [--severity all|hard|soft|monitor]
                                          [--strict] [--json] [--registry PATH] [--log PATH]
종료:
  0 — 차단 대상 결함 없음 / 1 — 차단 대상 1건 이상 / 2 — 사용법/레지스트리 에러

차단 규칙:
  --severity all (기본): HARD>0 → 1. --strict 면 SOFT>0 도 → 1. MONITOR 는 항상 비차단.
  --severity hard|soft|monitor: 해당 severity>0 → 1.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_lint_core as core  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="레지스트리 기반 한국어 문체 패턴 탐지기")
    ap.add_argument("path")
    ap.add_argument("--severity", choices=["all", "hard", "soft", "monitor"], default="all")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--registry", default=None)
    ap.add_argument("--log", default=None, help="MONITOR 결과를 append 할 로그 경로")
    args = ap.parse_args()

    if not os.path.exists(args.path):
        sys.stderr.write("[error] 파일 없음: %s\n" % args.path)
        sys.exit(2)

    reg_path = args.registry or core.DEFAULT_REGISTRY
    if not os.path.exists(reg_path):
        sys.stderr.write("[error] 레지스트리 없음: %s\n" % reg_path)
        sys.exit(2)

    patterns = core.load_registry(reg_path)
    findings = core.scan_file(args.path, patterns)

    counts = {"HARD": 0, "SOFT": 0, "MONITOR": 0}
    for fnd in findings:
        counts[fnd["severity"]] = counts.get(fnd["severity"], 0) + 1

    sev = args.severity
    if sev == "all":
        fail = counts["HARD"] > 0 or (args.strict and counts["SOFT"] > 0)
    elif sev == "hard":
        fail = counts["HARD"] > 0
    elif sev == "soft":
        fail = counts["SOFT"] > 0
    else:  # monitor
        fail = counts["MONITOR"] > 0

    if args.log and counts["MONITOR"] > 0:
        try:
            from datetime import datetime
            with open(args.log, "a", encoding="utf-8") as lf:
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                for fnd in findings:
                    if fnd["severity"] == "MONITOR":
                        lf.write("%s\t%s\t%s\tL%d\t%s\n" % (
                            ts, os.path.basename(args.path), fnd["id"], fnd["line"], fnd["text"]))
        except OSError:
            pass

    if args.json:
        import json
        print(json.dumps({
            "path": args.path, "counts": counts, "fail": fail, "findings": findings,
        }, ensure_ascii=False, indent=2))
    else:
        print("=== 한국어 문체 패턴 검출 — %s ===" % args.path)
        shown = {"HARD": 0, "SOFT": 0, "MONITOR": 0}
        for fnd in findings:
            sv = fnd["severity"]
            shown[sv] += 1
            if shown[sv] <= 8:
                rep = (" → " + "/".join(fnd["replacements"])) if fnd["replacements"] else ""
                print("[%s] %-22s L%d: %s%s" % (sv, fnd["id"], fnd["line"], fnd["text"], rep))
        print("요약: HARD=%d SOFT=%d MONITOR=%d · %s" % (
            counts["HARD"], counts["SOFT"], counts["MONITOR"], args.path))
        if fail:
            print("→ 차단(severity=%s%s): 수정 후 재검증" % (sev, ", strict" if args.strict else ""),
                  file=sys.stderr)

    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
