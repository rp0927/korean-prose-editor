#!/usr/bin/env python3
"""Load or guess a purpose pack. Does not read article raw text.

Usage:
  python3 load_purpose.py editorial
  python3 load_purpose.py auto --text-file draft.md --name draft.md
  python3 load_purpose.py auto --text-file draft.md --out contract.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from typing import Any

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK_DIR = os.path.join(SKILL, "references", "purpose-packs")
KNOWN = ("editorial", "column", "explainer", "paper", "report", "report-bok", "email", "digest")
REQUIRED = ("id", "ending", "structure", "prompt", "do_not")
ENDINGS = ("합니다체", "해요체", "한다체")

GUESS_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("editorial", ("사설", "논평", "해야 한다", "나서야 한다", "editorial")),
    ("paper", ("초록", "서론", "참고문헌", "본 연구", "방법론", "연구 가설", "abstract", ".pdf")),
    ("email", ("받는이", "요청 드립", "검토 부탁", "안녕하십니까", "제목:", "회신", "첨부파일")),
    ("digest", ("주간", "다이제스트", "뉴스레터", "digest")),
    # 기관명만으로는 고르지 않는다. 이슈노트 장르를 직접 가리키는 단서만 쓴다.
    ("report-bok", ("이슈노트", "BOK 이슈", "공식견해가 아니")),
    ("report", ("보고서", "브리핑", "안내드립니다", "결론부터", "현황 보고")),
    ("explainer", ("해설", "쉽게 말하면", "개념은")),
]


def pack_path(purpose_id: str) -> str:
    return os.path.join(PACK_DIR, f"{purpose_id}.json")


def load_pack(purpose_id: str) -> dict[str, Any]:
    if purpose_id not in KNOWN:
        raise ValueError(f"unknown purpose: {purpose_id}")
    path = pack_path(purpose_id)
    if not os.path.isfile(path):
        raise ValueError(f"purpose pack missing: {path}")
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    for key in REQUIRED:
        if key not in data:
            raise ValueError(f"purpose pack {purpose_id} missing {key}")
    if data.get("id") != purpose_id:
        raise ValueError(f"purpose pack id mismatch: {data.get('id')} != {purpose_id}")
    if data.get("ending") not in ENDINGS:
        raise ValueError(f"purpose pack {purpose_id} has bad ending")
    if not isinstance(data.get("structure"), list) or not data["structure"]:
        raise ValueError(f"purpose pack {purpose_id} needs structure")
    if not isinstance(data.get("do_not"), list) or not data["do_not"]:
        raise ValueError(f"purpose pack {purpose_id} needs do_not")
    return data


def guess_purpose(text: str, name: str = "") -> tuple[str, str]:
    blob = f"{name}\n{text[:1500]}"
    for purpose_id, needles in GUESS_RULES:
        for needle in needles:
            if needle.lower() in blob.lower():
                return purpose_id, f"{needle!r} in title/opening"
    return "column", "no purpose cue; default column"


def build_contract(
    purpose: str,
    *,
    text: str = "",
    name: str = "",
) -> dict[str, Any]:
    guessed = False
    reason = "explicit"
    purpose_id = purpose
    if purpose in {"", "auto"}:
        purpose_id, reason = guess_purpose(text, name)
        guessed = True
    pack = load_pack(purpose_id)
    return {
        "purpose": purpose_id,
        "guessed": guessed,
        "guess_reason": reason,
        "ending": pack["ending"],
        "target_sentence_chars": pack.get("target_sentence_chars"),
        "long_sentence_ratio_max": pack.get("long_sentence_ratio_max"),
        "allow": pack.get("allow") or [],
        "avoid": pack.get("avoid") or [],
        "structure": pack["structure"],
        "special": pack.get("special") or [],
        "prompt": pack["prompt"],
        "do_not": pack["do_not"],
        "source_note": pack.get("source_note") or "",
    }


def write_contract(contract: dict[str, Any], path: str) -> None:
    destination = os.path.abspath(path)
    directory = os.path.dirname(destination) or "."
    if os.path.islink(directory):
        raise ValueError(f"심볼릭 링크 디렉터리에는 기록할 수 없습니다: {directory}")
    os.makedirs(directory, exist_ok=True)
    if os.path.lexists(destination) and os.path.islink(destination):
        raise ValueError(f"심볼릭 링크 경로에는 기록할 수 없습니다: {destination}")
    descriptor, temporary = tempfile.mkstemp(
        prefix=".contract-", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            json.dump(contract, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if os.path.lexists(destination) and os.path.islink(destination):
            raise ValueError(f"심볼릭 링크 경로에는 기록할 수 없습니다: {destination}")
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="목적 팩 로드/추정")
    ap.add_argument("purpose", help="editorial|column|...|auto")
    ap.add_argument("--text-file", default=None)
    ap.add_argument("--name", default="")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    text = ""
    name = args.name
    if args.text_file:
        with open(args.text_file, "r", encoding="utf-8") as handle:
            text = handle.read()
        if not name:
            name = os.path.basename(args.text_file)
    try:
        contract = build_contract(args.purpose, text=text, name=name)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    if args.out:
        write_contract(contract, args.out)
        print(f"contract → {args.out} ({contract['purpose']})")
    else:
        json.dump(contract, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
