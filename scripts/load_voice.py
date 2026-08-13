#!/usr/bin/env python3
"""Load an abstract voice pack. Does not imitate named people.

Usage:
  python3 load_voice.py folk-analogy
  python3 load_voice.py --list
  python3 load_voice.py auto --text-file draft.md
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK_DIR = os.path.join(SKILL, "references", "voice-packs")
REQUIRED = ("id", "label", "summary", "traits", "moves", "avoid", "prompt", "do_not")

# Functional cues only.  They route information layouts; they do not identify
# or reproduce any person's style.
VOICE_CUES: dict[str, list[tuple[int, tuple[str, ...]]]] = {
    "number-first": [
        (3, ("측정 기준", "분모", "전년 대비", "전월 대비")),
        (2, ("비율", "단위", "증가율", "감소율", "평균", "중앙값")),
    ],
    "blunt-invert": [
        (3, ("결론부터", "실패 조건", "판단을 바꿀")),
        (2, ("핵심 결론", "전제 조건", "반대 근거")),
    ],
    "calm-reframe": [
        (3, ("전제와 사실", "가정과 관찰", "질문을 바꾸")),
        (2, ("숨은 가정", "검증 가능한", "확인된 사실")),
    ],
    "loud-build": [
        (3, ("담당자는", "완료 조건", "기한은")),
        (2, ("실행한다", "다음 행동", "까지 완료")),
    ],
    "war-story": [
        (3, ("사건이 발생", "그 결과", "당시에는")),
        (2, ("경험에서 확인", "관찰된 결과", "이후에는")),
    ],
    "puzzle-essay": [
        (3, ("관찰에서 시작", "가능한 설명", "반례는")),
        (2, ("관찰하면", "설명 후보", "확인되지 않은")),
    ],
    "folk-analogy": [
        (3, ("공통점은", "차이점은", "비교의 한계")),
        (2, ("와 비교하면", "비교 대상", "비슷하지만")),
    ],
    "system-map": [
        (3, ("구성 요소", "의존 관계", "입력과 출력")),
        (2, ("영향을 준", "관계는", "반복 과정")),
    ],
    "cycle-prepare": [
        (3, ("조건이 달라지", "경우에는", "시나리오별")),
        (2, ("현재 조건", "변화 조건", "대응한다")),
    ],
    "aphorism-cut": [
        (3, ("핵심 원칙", "성립 조건", "예외는")),
        (2, ("한 문장으로", "요약하면", "공통 판단")),
    ],
    "ship-short": [
        (3, ("다음 행동은", "바로 할 일", "완료 기준")),
        (2, ("현재 상태", "한 가지 행동", "까지 한다")),
    ],
    "coach-tradeoff": [
        (3, ("이점과 비용", "선택지별", "판단 기준")),
        (2, ("장점은", "단점은", "다음 단계는", "대신")),
    ],
    "reflexive-loop": [
        (3, ("피드백 순환", "되먹임", "다시 영향을")),
        (2, ("강화된다", "약화된다", "순환이 멈")),
    ],
    "classify-first": [
        (3, ("분류 기준", "유형별", "종류가 다르")),
        (2, ("범주를 나누", "같은 이름이지만", "적용 범위")),
    ],
    "myth-bust": [
        (3, ("통념과 근거", "주장을 검토", "자료와 대조")),
        (2, ("흔히 말하지만", "일치하지 않", "맞는 부분")),
    ],
    "punch-odds": [
        (3, ("손실과 이득", "판단을 바꿀", "기대 손익")),
        (2, ("비용 대비", "이득은", "손실은")),
    ],
}

VOICE_REGEX: list[tuple[str, int, re.Pattern[str]]] = [
    ("number-first", 2, re.compile(r"\d+(?:\.\d+)?\s*%")),
    ("number-first", 1, re.compile(r"\d+\s*(?:억|만원)")),
    ("punch-odds", 2, re.compile(r"(?:손실|비용)\s*\d[^\n]{0,24}(?:이득|편익)\s*\d")),
]

PURPOSE_BIAS: dict[str, dict[str, int]] = {
    "editorial": {"blunt-invert": 1, "calm-reframe": 1},
    "report": {"number-first": 1, "system-map": 1},
    "email": {"coach-tradeoff": 2},
    "paper": {"classify-first": 1, "puzzle-essay": 1},
    "digest": {"myth-bust": 1, "number-first": 1},
    "explainer": {"classify-first": 1, "system-map": 1},
    "column": {"folk-analogy": 1, "puzzle-essay": 1},
}

def known_ids() -> tuple[str, ...]:
    names = []
    if os.path.isdir(PACK_DIR):
        for name in sorted(os.listdir(PACK_DIR)):
            if name.endswith(".json") and not name.startswith("."):
                names.append(name[:-5])
    return tuple(names)


def resolve_id(voice: str) -> str:
    raw = (voice or "").strip()
    if not raw:
        raise ValueError("voice id empty")
    key = raw.lower().replace("_", "-")
    if key in {"none", "off", "-"}:
        raise ValueError("voice disabled")
    if key in known_ids():
        return key
    raise ValueError(f"unknown voice: {voice}")


def pack_path(voice_id: str) -> str:
    return os.path.join(PACK_DIR, f"{voice_id}.json")


def load_pack(voice: str) -> dict[str, Any]:
    voice_id = resolve_id(voice)
    path = pack_path(voice_id)
    if not os.path.isfile(path):
        raise ValueError(f"voice pack missing: {path}")
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    for key in REQUIRED:
        if key not in data:
            raise ValueError(f"voice pack {voice_id} missing {key}")
    if data.get("id") != voice_id:
        raise ValueError(f"voice pack id mismatch: {data.get('id')} != {voice_id}")
    if not isinstance(data["traits"], list) or len(data["traits"]) < 3:
        raise ValueError(f"voice pack {voice_id} needs 3+ traits")
    return data


def _label_of(voice_id: str) -> str:
    path = pack_path(voice_id)
    if not os.path.isfile(path):
        return voice_id
    with open(path, encoding="utf-8") as handle:
        return json.load(handle).get("label") or voice_id


def score_voices(
    text: str,
    *,
    purpose: str | None = None,
    name: str = "",
) -> list[dict[str, Any]]:
    blob = f"{name}\n{text}"
    lower = blob.lower()
    tallies: dict[str, dict[str, Any]] = {}
    for voice_id, bands in VOICE_CUES.items():
        hits: list[str] = []
        score = 0
        for weight, needles in bands:
            for needle in needles:
                if needle.lower() in lower:
                    score += weight
                    if needle not in hits:
                        hits.append(needle)
        tallies[voice_id] = {"id": voice_id, "score": score, "hits": hits}

    for voice_id, weight, pattern in VOICE_REGEX:
        found = pattern.findall(blob)
        if found:
            row = tallies.setdefault(
                voice_id, {"id": voice_id, "score": 0, "hits": []}
            )
            row["score"] += weight
            sample = found[0]
            if not isinstance(sample, str):
                sample = "".join(str(part) for part in sample)
            if sample not in row["hits"]:
                row["hits"].append(sample)

    if purpose and purpose in PURPOSE_BIAS:
        for voice_id, bonus in PURPOSE_BIAS[purpose].items():
            row = tallies.get(voice_id)
            if row and row["hits"]:
                row["score"] += bonus

    ranked = []
    for voice_id, row in tallies.items():
        if row["score"] <= 0:
            continue
        ranked.append({
            "id": voice_id,
            "label": _label_of(voice_id),
            "score": row["score"],
            "hits": row["hits"][:6],
        })
    ranked.sort(key=lambda item: (-item["score"], item["id"]))
    return ranked


def guess_voice(
    text: str,
    *,
    purpose: str | None = None,
    name: str = "",
) -> dict[str, Any]:
    ranked = score_voices(text, purpose=purpose, name=name)
    if not ranked:
        return {
            "id": None,
            "label": None,
            "score": 0,
            "reason": "단서 없음",
            "hits": [],
            "alternatives": [],
            "ranked": [],
        }
    top = ranked[0]
    hits = top["hits"]
    reason = ", ".join(hits[:4]) if hits else f"점수 {top['score']}"
    return {
        "id": top["id"],
        "label": top["label"],
        "score": top["score"],
        "reason": reason,
        "hits": hits,
        "alternatives": ranked[1:3],
        "ranked": ranked[:5],
    }


def format_guess(report: dict[str, Any], *, applied: bool = False) -> str:
    if not report.get("id"):
        return "어투 제안: 단서 없음 (적용 안 함)"
    head = "어투 적용" if applied else "어투 제안"
    line = (
        f"{head}: {report['id']} ({report['label']}) · "
        f"점수 {report['score']} · 근거: {report['reason']}"
    )
    alts = report.get("alternatives") or []
    if alts:
        bits = [f"{item['id']} ({item['label']}) {item['score']}" for item in alts]
        line += "\n  대안: " + ", ".join(bits)
    return line


def _merge_pack(contract: dict[str, Any], voice: str) -> dict[str, Any]:
    pack = load_pack(voice)
    out = dict(contract)
    out["voice"] = pack["id"]
    out["voice_label"] = pack["label"]
    out["voice_summary"] = pack["summary"]
    out["voice_traits"] = list(pack["traits"])
    extra_prompt = pack["prompt"].rstrip()
    base = (out.get("prompt") or "").rstrip()
    out["prompt"] = f"{base}\n{extra_prompt}" if base else extra_prompt
    out["avoid"] = list(out.get("avoid") or []) + list(pack["avoid"])
    out["special"] = list(out.get("special") or []) + list(pack["moves"])
    out["do_not"] = list(out.get("do_not") or []) + list(pack["do_not"])
    if pack.get("target_sentence_chars") is not None:
        out["target_sentence_chars"] = pack["target_sentence_chars"]
    return out


def apply_voice(
    contract: dict[str, Any],
    voice: str | None,
    *,
    text: str = "",
    name: str = "",
) -> dict[str, Any]:
    purpose = contract.get("purpose")
    report = guess_voice(text, purpose=purpose, name=name)
    key = (voice or "").strip().lower().replace("_", "-")
    if not key or key in {"none", "off", "-"}:
        out = dict(contract)
        out["voice_report"] = {
            "id": report["id"],
            "label": report["label"],
            "score": report["score"],
            "reason": report["reason"],
            "alternatives": report["alternatives"],
        }
        return out
    if key == "auto":
        if not report["id"]:
            out = dict(contract)
            out["voice_guessed"] = True
            out["voice_reason"] = report["reason"]
            out["voice_report"] = {
                "id": None,
                "label": None,
                "score": 0,
                "reason": report["reason"],
                "alternatives": [],
            }
            return out
        out = _merge_pack(contract, report["id"])
        out["voice_guessed"] = True
        out["voice_reason"] = report["reason"]
        out["voice_report"] = {
            "id": report["id"],
            "label": report["label"],
            "score": report["score"],
            "reason": report["reason"],
            "alternatives": report["alternatives"],
        }
        return out
    out = _merge_pack(contract, voice)
    out["voice_guessed"] = False
    out["voice_reason"] = "explicit"
    out["voice_report"] = {
        "id": report["id"],
        "label": report["label"],
        "score": report["score"],
        "reason": report["reason"],
        "alternatives": report["alternatives"],
    }
    return out


def catalog() -> list[dict[str, Any]]:
    rows = []
    for voice_id in known_ids():
        pack = load_pack(voice_id)
        rows.append({
            "id": pack["id"],
            "label": pack["label"],
            "summary": pack["summary"],
            "traits": pack["traits"],
        })
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="추상 어투 팩 로드")
    ap.add_argument("voice", nargs="?", help="folk-analogy | auto | ...")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--text-file", default=None)
    ap.add_argument("--purpose", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.list or not args.voice:
        for row in catalog():
            traits = " · ".join(row["traits"])
            print(f"{row['id']}\t{row['label']}\t{row['summary']}\t{traits}")
        return 0
    if args.voice.lower() in {"auto", "guess"}:
        text = ""
        name = ""
        if args.text_file:
            with open(args.text_file, encoding="utf-8") as handle:
                text = handle.read()
            name = os.path.basename(args.text_file)
        report = guess_voice(text, purpose=args.purpose, name=name)
        if args.json:
            json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
            sys.stdout.write("\n")
        else:
            print(format_guess(report, applied=False))
        return 0 if report["id"] else 0
    try:
        pack = load_pack(args.voice)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    json.dump(pack, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
