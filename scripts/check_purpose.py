#!/usr/bin/env python3
"""Report whether a finished draft matches the purpose contract.

Warnings only. Does not fail a run for length drift.
Exit 1 only when --strict and the edited text introduced a new ending mismatch
against the contract ending.

Usage:
  python3 check_purpose.py --outdir DIR
  python3 check_purpose.py --outdir DIR --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_consistency as vc  # noqa: E402


def _cores(path: str) -> list[str]:
    with open(path, "r", encoding="utf-8") as handle:
        return vc.prose_cores(handle.read())


def _median(values: list[int]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def check_dir(outdir: str) -> dict:
    contract_path = os.path.join(outdir, "contract.json")
    final_path = os.path.join(outdir, "final.md")
    segments_path = os.path.join(outdir, "segments.json")
    if not os.path.isfile(contract_path):
        return {"present": False, "warnings": [], "purpose": None}
    with open(contract_path, "r", encoding="utf-8") as handle:
        contract = json.load(handle)
    if not os.path.isfile(final_path):
        return {
            "present": True,
            "purpose": contract.get("purpose"),
            "warnings": ["final.md 없음"],
            "contract": contract,
        }

    after = _cores(final_path)
    before = None
    if os.path.isfile(segments_path):
        with open(segments_path, encoding="utf-8") as handle:
            before = [
                item["core"]
                for item in json.load(handle)["segments"]
                if item["kind"] == "prose"
            ]
    target = contract.get("ending")
    endings = vc.check_endings(after, before, target=target)
    warnings: list[str] = []
    if endings.get("issue") and endings.get("introduced_total", 0):
        warnings.append(
            f"종결이 목표 {target}와 어긋나게 편집됨 "
            f"(도입 {endings.get('introduced_total')}건)"
        )
    elif endings.get("dominant") not in {None, "기타", target} and not before:
        warnings.append(f"우세 종결 {endings.get('dominant')} ≠ 목표 {target}")

    lengths = [len(core) for core in after]
    median = _median(lengths)
    target_len = contract.get("target_sentence_chars")
    if target_len and median is not None and abs(median - target_len) > 20:
        warnings.append(
            f"문장 길이 중앙값 {median:.0f}자가 목표 {target_len}자에서 20자를 넘음 (보고만)"
        )

    long_max = contract.get("long_sentence_ratio_max")
    if long_max is not None and lengths:
        long_ratio = sum(1 for n in lengths if n > 80) / len(lengths)
        if long_ratio > long_max + 0.05:
            warnings.append(
                f"긴 문장 비율 {long_ratio:.2f} > 목표 {long_max:.2f} (보고만)"
            )

    return {
        "present": True,
        "purpose": contract.get("purpose"),
        "guessed": contract.get("guessed"),
        "guess_reason": contract.get("guess_reason"),
        "ending": target,
        "dominant": endings.get("dominant"),
        "median_sentence_chars": median,
        "warnings": warnings,
        "introduced_ending_mismatch": bool(endings.get("introduced_total")),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="목적 계약 보고")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)
    report = check_dir(args.outdir)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if not report.get("present"):
            print("목적 계약 없음")
            return 0
        print(
            f"목적 {report.get('purpose')} · 목표 종결 {report.get('ending')} · "
            f"우세 {report.get('dominant')} · 추정 {report.get('guessed')}"
        )
        if report.get("guess_reason"):
            print(f"  추정 근거: {report['guess_reason']}")
        if report.get("median_sentence_chars") is not None:
            print(f"  문장 중앙값: {report['median_sentence_chars']:.0f}자")
        if report["warnings"]:
            for item in report["warnings"]:
                print(f"  경고: {item}")
        else:
            print("  목적 보고: 이상 없음")
    if args.strict and report.get("introduced_ending_mismatch"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
