#!/usr/bin/env python3
"""Build a format-pack outline and slot file from notes or a contract.

Usage:
  python3 draft_outline.py --outdir DIR
  python3 draft_outline.py --outdir DIR --format email-brief
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import load_module as mods  # noqa: E402

HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$")


def _safe_slot_text(value: str, *, field: str, position: int | None = None) -> str:
    for character in value:
        if character in "\t\r\n":
            continue
        if unicodedata.category(character) in {"Cc", "Cf", "Zl", "Zp"}:
            where = f"slots 항목 {position}의 " if position is not None else "slots JSON의 "
            raise ValueError(f"{where}{field}에 숨은 제어 문자를 쓸 수 없습니다")
    return value


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def _write_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def _paragraphs(text: str) -> list[str]:
    blocks = []
    buf: list[str] = []
    for line in text.splitlines():
        if line.strip() == "":
            if buf:
                blocks.append("\n".join(buf).strip())
                buf = []
            continue
        buf.append(line.rstrip())
    if buf:
        blocks.append("\n".join(buf).strip())
    return [block for block in blocks if block]


def assign_slots(text: str, outline: list[dict]) -> tuple[list[dict], str]:
    unused = _paragraphs(text)
    slots = []
    for spec in outline:
        title = spec["title"]
        matched = []
        keep = []
        for block in unused:
            first = block.splitlines()[0]
            match = HEADING_RE.match(first)
            heading = match.group(2).strip() if match else ""
            if heading == title or title in first[:40]:
                content = "\n".join(block.splitlines()[1:]).strip() if match else block
                matched.append(content)
            else:
                keep.append(block)
        unused = keep
        slots.append({
            "id": spec["id"],
            "title": title,
            "hint": spec.get("hint") or "",
            "body": "\n\n".join(part for part in matched if part),
        })
    leftover = "\n\n".join(unused)
    # First empty slot gets leftover if nothing was assigned.
    if leftover and not any(slot["body"] for slot in slots):
        slots[0]["body"] = leftover
        leftover = ""
    return slots, leftover


def render_outline(pack: dict, slots: list[dict], leftover: str, contract: dict) -> str:
    lines = [
        f"# 초안 — {pack['label']}",
        "",
        f"- 형식: `{pack['id']}` · {pack['summary']}",
        f"- 목적: {contract.get('purpose') or '없음'}",
        f"- 어투: {contract.get('voice_label') or contract.get('voice') or '없음'}",
        f"- 맞춤법: {contract.get('grammar_label') or contract.get('grammar') or '없음'}",
        f"- 표현: {contract.get('expression_label') or contract.get('expression') or '없음'}",
        "",
    ]
    for slot in slots:
        lines.append(f"## {slot['title']}")
        lines.append(f"<!-- slot: {slot['id']} -->")
        lines.append(f"_{slot['hint']}_")
        lines.append("")
        lines.append(slot["body"] or "(이 칸을 채운다)")
        lines.append("")
    if leftover:
        lines.append("## 아직 안 나눈 메모")
        lines.append("")
        lines.append(leftover)
        lines.append("")
    return "\n".join(lines)


def render_draft(pack: dict, slots: list[dict], leftover: str) -> str:
    lines = [f"# {pack['label']}", ""]
    for slot in slots:
        if not slot["body"]:
            continue
        lines.append(f"## {slot['title']}")
        lines.append("")
        lines.append(slot["body"])
        lines.append("")
    if leftover:
        lines.append("## 메모")
        lines.append("")
        lines.append(leftover)
        lines.append("")
    if len(lines) <= 2:
        lines.append("(칸이 비어 있다. outline.md의 힌트를 채운 뒤 다시 만든다.)")
        lines.append("")
    return "\n".join(lines)


def build(outdir: str, *, format_id: str | None = None) -> dict:
    contract = {}
    contract_path = os.path.join(outdir, "contract.json")
    if os.path.isfile(contract_path):
        contract = json.loads(_read(contract_path))
    text = ""
    for name in ("01_input.txt", "notes.md"):
        path = os.path.join(outdir, name)
        if os.path.isfile(path):
            text = _read(path)
            break
    chosen = format_id or contract.get("format")
    if not chosen:
        guess = mods.guess_layer(
            "format", text, purpose=contract.get("purpose")
        )
        chosen = guess["id"]
    if not chosen:
        raise ValueError("format pack을 고르지 못했다")
    pack = mods.load_pack("format", chosen)
    outline = pack.get("outline") or []
    if not outline:
        raise ValueError(f"format pack {chosen} has no outline")
    slots, leftover = assign_slots(text, outline)
    payload = {
        "format": pack["id"],
        "label": pack["label"],
        "purpose": contract.get("purpose"),
        "slots": slots,
        "leftover": leftover,
    }
    _write_json(os.path.join(outdir, "slots.json"), payload)
    _write(os.path.join(outdir, "outline.md"), render_outline(pack, slots, leftover, contract))
    _write(os.path.join(outdir, "draft.md"), render_draft(pack, slots, leftover))
    return payload


def apply_slots(outdir: str, slots_path: str | None = None) -> dict:
    path = slots_path or os.path.join(outdir, "slots.json")
    payload = json.loads(_read(path))
    if not isinstance(payload, dict):
        raise ValueError("slots JSON 최상위 값은 객체여야 합니다")
    allowed = {"format", "label", "purpose", "slots", "leftover"}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ValueError("slots JSON에 알 수 없는 필드가 있습니다: " + ", ".join(unknown))
    format_id = payload.get("format")
    if not isinstance(format_id, str) or not format_id.strip():
        raise ValueError("slots JSON의 format은 비어 있지 않은 문자열이어야 합니다")
    slots = payload.get("slots")
    if not isinstance(slots, list):
        raise ValueError("slots JSON의 slots는 배열이어야 합니다")
    validated_slots = []
    used_ids = set()
    for position, slot in enumerate(slots, 1):
        if not isinstance(slot, dict):
            raise ValueError(f"slots 항목 {position}은 객체여야 합니다")
        if set(slot) != {"id", "title", "hint", "body"}:
            raise ValueError(
                f"slots 항목 {position}은 id, title, hint, body만 가져야 합니다"
            )
        for field in ("id", "title", "hint", "body"):
            if not isinstance(slot[field], str):
                raise ValueError(f"slots 항목 {position}의 {field}는 문자열이어야 합니다")
            _safe_slot_text(slot[field], field=field, position=position)
        if not slot["id"] or not slot["title"]:
            raise ValueError(f"slots 항목 {position}의 id와 title은 비울 수 없습니다")
        if slot["id"] in used_ids:
            raise ValueError(f"slots에 중복 id가 있습니다: {slot['id']}")
        used_ids.add(slot["id"])
        validated_slots.append(dict(slot))
    leftover = payload.get("leftover", "")
    if not isinstance(leftover, str):
        raise ValueError("slots JSON의 leftover는 문자열이어야 합니다")
    _safe_slot_text(leftover, field="leftover")
    payload = dict(payload)
    payload["format"] = format_id.strip()
    payload["slots"] = validated_slots
    payload["leftover"] = leftover
    contract = {}
    contract_path = os.path.join(outdir, "contract.json")
    if os.path.isfile(contract_path):
        contract = json.loads(_read(contract_path))
    pack = mods.load_pack("format", payload["format"])
    _write_json(os.path.join(outdir, "slots.json"), payload)
    _write(os.path.join(outdir, "outline.md"), render_outline(pack, payload["slots"], leftover, contract))
    _write(os.path.join(outdir, "draft.md"), render_draft(pack, payload["slots"], leftover))
    filled = sum(1 for slot in payload["slots"] if (slot.get("body") or "").strip())
    return {
        "format": payload["format"],
        "slots": len(payload["slots"]),
        "filled": filled,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="형식 초안 골격")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--format", default=None)
    ap.add_argument("--apply-slots", action="store_true")
    ap.add_argument("--slots", default=None)
    args = ap.parse_args(argv)
    try:
        if args.apply_slots:
            result = apply_slots(args.outdir, args.slots)
            print(
                f"슬롯 반영 {result['filled']}/{result['slots']} · "
                f"{os.path.join(os.path.abspath(args.outdir), 'draft.md')}"
            )
            return 0
        payload = build(args.outdir, format_id=args.format)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    print(
        f"초안 {payload['format']} ({payload['label']}) · "
        f"칸 {len(payload['slots'])} · "
        f"{os.path.join(os.path.abspath(args.outdir), 'outline.md')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
