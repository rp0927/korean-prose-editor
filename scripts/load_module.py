#!/usr/bin/env python3
"""Generic writing-layer packs: grammar, expression, format.

New layer = references/layers.json entry + <pack_dir>/*.json (cues inside the pack).
Voice stays in load_voice.py.

Usage:
  python3 load_module.py --list
  python3 load_module.py grammar --list
  python3 load_module.py format auto --text-file notes.md --purpose email
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = os.path.join(SKILL, "references")
LAYERS_PATH = os.path.join(REF, "layers.json")
REQUIRED = ("id", "layer", "label", "summary", "traits", "prompt", "do_not")

def _read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def layer_index() -> list[dict[str, Any]]:
    data = _read_json(LAYERS_PATH)
    layers = data.get("layers") or []
    if not layers:
        raise ValueError("layers.json has no layers")
    return layers


def layer_meta(layer_id: str) -> dict[str, Any]:
    for item in layer_index():
        if item.get("id") == layer_id:
            return item
    raise ValueError(f"unknown layer: {layer_id}")


def pack_dir(layer_id: str) -> str:
    meta = layer_meta(layer_id)
    return os.path.join(REF, meta["pack_dir"])


def known_ids(layer_id: str) -> tuple[str, ...]:
    directory = pack_dir(layer_id)
    names = []
    if os.path.isdir(directory):
        for name in sorted(os.listdir(directory)):
            if name.endswith(".json") and not name.startswith("."):
                names.append(name[:-5])
    return tuple(names)


def load_pack(layer_id: str, pack_id: str) -> dict[str, Any]:
    if pack_id not in known_ids(layer_id):
        raise ValueError(f"unknown {layer_id} pack: {pack_id}")
    path = os.path.join(pack_dir(layer_id), f"{pack_id}.json")
    data = _read_json(path)
    for key in REQUIRED:
        if key not in data:
            raise ValueError(f"{layer_id}/{pack_id} missing {key}")
    if data.get("id") != pack_id:
        raise ValueError(f"pack id mismatch: {data.get('id')} != {pack_id}")
    if data.get("layer") != layer_id:
        raise ValueError(f"pack layer mismatch: {data.get('layer')} != {layer_id}")
    if not isinstance(data["traits"], list) or len(data["traits"]) < 2:
        raise ValueError(f"{layer_id}/{pack_id} needs 2+ traits")
    return data


def _label_of(layer_id: str, pack_id: str) -> str:
    try:
        return load_pack(layer_id, pack_id)["label"]
    except ValueError:
        return pack_id


def score_layer(
    layer_id: str,
    text: str,
    *,
    purpose: str | None = None,
    name: str = "",
) -> list[dict[str, Any]]:
    blob = f"{name}\n{text}"
    lower = blob.lower()
    tallies: dict[str, dict[str, Any]] = {}
    for pack_id in known_ids(layer_id):
        pack = load_pack(layer_id, pack_id)
        hits: list[str] = []
        score = 0
        for band in pack.get("cues") or []:
            weight = int(band.get("weight") or 1)
            for needle in band.get("needles") or []:
                if str(needle).lower() in lower:
                    score += weight
                    if needle not in hits:
                        hits.append(str(needle))
        for band in pack.get("regex_cues") or []:
            weight = int(band.get("weight") or 1)
            pattern = re.compile(str(band.get("pattern") or ""))
            found = pattern.findall(blob)
            if found:
                score += weight
                sample = found[0]
                if not isinstance(sample, str):
                    sample = "".join(str(part) for part in sample)
                if sample not in hits:
                    hits.append(sample)
        tallies[pack_id] = {"id": pack_id, "score": score, "hits": hits}

    meta = layer_meta(layer_id)
    mapped = (meta.get("purpose_map") or {}).get(purpose) if purpose else None
    if mapped and mapped in tallies:
        row = tallies[mapped]
        row["score"] += 2
        if "목적대응" not in row["hits"]:
            row["hits"].append("목적대응")

    ranked = []
    for pack_id, row in tallies.items():
        if row["score"] <= 0:
            continue
        ranked.append({
            "id": pack_id,
            "label": _label_of(layer_id, pack_id),
            "score": row["score"],
            "hits": row["hits"][:6],
        })
    ranked.sort(key=lambda item: (-item["score"], item["id"]))
    return ranked


def guess_layer(
    layer_id: str,
    text: str,
    *,
    purpose: str | None = None,
    name: str = "",
) -> dict[str, Any]:
    meta = layer_meta(layer_id)
    ranked = score_layer(layer_id, text, purpose=purpose, name=name)
    fallback = meta.get("fallback")
    mapped = (meta.get("purpose_map") or {}).get(purpose) if purpose else None
    if layer_id == "format" and mapped in known_ids(layer_id):
        selected = next((item for item in ranked if item["id"] == mapped), None)
        if selected is None:
            selected = {
                "id": mapped,
                "label": _label_of(layer_id, mapped),
                "score": 0,
                "hits": [],
            }
        alternatives = [item for item in ranked if item["id"] != mapped][:2]
        return {
            "id": mapped,
            "label": selected["label"],
            "score": selected["score"],
            "reason": f"목적 {purpose}의 기본 {meta['label']}",
            "hits": selected.get("hits") or [],
            "alternatives": alternatives,
            "ranked": [selected] + [item for item in ranked if item["id"] != mapped][:4],
            "fallback": False,
            "purpose_bound": True,
        }
    if not ranked:
        chosen = fallback if fallback in known_ids(layer_id) else None
        return {
            "id": chosen,
            "label": _label_of(layer_id, chosen) if chosen else None,
            "score": 0,
            "reason": "단서 없음 · 기본값" if chosen else "단서 없음",
            "hits": [],
            "alternatives": [],
            "ranked": [],
            "fallback": True,
        }
    top = ranked[0]
    reason = ", ".join(top["hits"][:4]) if top["hits"] else f"점수 {top['score']}"
    return {
        "id": top["id"],
        "label": top["label"],
        "score": top["score"],
        "reason": reason,
        "hits": top["hits"],
        "alternatives": ranked[1:3],
        "ranked": ranked[:5],
        "fallback": False,
    }


def format_guess(layer_id: str, report: dict[str, Any], *, applied: bool = False) -> str:
    meta = layer_meta(layer_id)
    head = f"{meta['label']} 적용" if applied else f"{meta['label']} 제안"
    if not report.get("id"):
        return f"{head}: 단서 없음 (적용 안 함)"
    line = (
        f"{head}: {report['id']} ({report['label']}) · "
        f"점수 {report.get('score', 0)} · 근거: {report.get('reason')}"
    )
    alts = report.get("alternatives") or []
    if alts:
        bits = [f"{item['id']} ({item['label']}) {item['score']}" for item in alts]
        line += "\n  대안: " + ", ".join(bits)
    return line


def _merge_pack(contract: dict[str, Any], layer_id: str, pack_id: str) -> dict[str, Any]:
    pack = load_pack(layer_id, pack_id)
    out = dict(contract)
    out[layer_id] = pack["id"]
    out[f"{layer_id}_label"] = pack["label"]
    out[f"{layer_id}_summary"] = pack["summary"]
    out[f"{layer_id}_traits"] = list(pack["traits"])
    extra = (pack.get("prompt") or "").rstrip()
    base = (out.get("prompt") or "").rstrip()
    out["prompt"] = f"{base}\n{extra}" if base else extra
    out["avoid"] = list(out.get("avoid") or []) + list(pack.get("avoid") or [])
    out["special"] = list(out.get("special") or []) + list(pack.get("moves") or [])
    out["do_not"] = list(out.get("do_not") or []) + list(pack.get("do_not") or [])
    if pack.get("outline"):
        out["format_outline"] = pack["outline"]
    apply = pack.get("apply") or {}
    if apply:
        out[f"{layer_id}_apply"] = apply
    return out


def apply_layer(
    contract: dict[str, Any],
    layer_id: str,
    choice: str | None,
    *,
    text: str = "",
    name: str = "",
) -> dict[str, Any]:
    purpose = contract.get("purpose")
    report = guess_layer(layer_id, text, purpose=purpose, name=name)
    public = {
        "id": report["id"],
        "label": report["label"],
        "score": report["score"],
        "reason": report["reason"],
        "alternatives": report["alternatives"],
    }
    key = (choice or "").strip().lower().replace("_", "-")
    if key in {"", "auto"}:
        if not report["id"]:
            out = dict(contract)
            out[f"{layer_id}_guessed"] = True
            out[f"{layer_id}_reason"] = report["reason"]
            out[f"{layer_id}_report"] = public
            return out
        out = _merge_pack(contract, layer_id, report["id"])
        out[f"{layer_id}_guessed"] = True
        out[f"{layer_id}_reason"] = report["reason"]
        out[f"{layer_id}_report"] = public
        return out
    if key in {"none", "off", "-"}:
        out = dict(contract)
        out[f"{layer_id}_report"] = public
        return out
    out = _merge_pack(contract, layer_id, choice)
    out[f"{layer_id}_guessed"] = False
    out[f"{layer_id}_reason"] = "explicit"
    out[f"{layer_id}_report"] = public
    return out


def apply_all(
    contract: dict[str, Any],
    choices: dict[str, str | None],
    *,
    text: str = "",
    name: str = "",
) -> dict[str, Any]:
    out = contract
    for meta in layer_index():
        layer_id = meta["id"]
        out = apply_layer(
            out,
            layer_id,
            choices.get(layer_id),
            text=text,
            name=name,
        )
    return out


def catalog(layer_id: str | None = None) -> list[dict[str, Any]]:
    layers = [layer_id] if layer_id else [item["id"] for item in layer_index()]
    rows = []
    for lid in layers:
        for pack_id in known_ids(lid):
            pack = load_pack(lid, pack_id)
            rows.append({
                "layer": lid,
                "id": pack["id"],
                "label": pack["label"],
                "summary": pack["summary"],
                "traits": pack["traits"],
            })
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="맞춤법·표현·형식 레이어")
    ap.add_argument("layer", nargs="?", help="grammar|expression|format")
    ap.add_argument("choice", nargs="?", help="pack id 또는 auto")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--text-file", default=None)
    ap.add_argument("--purpose", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.list or not args.layer:
        for row in catalog(args.layer if args.layer and args.layer != "auto" else None):
            traits = " · ".join(row["traits"])
            print(f"{row['layer']}\t{row['id']}\t{row['label']}\t{row['summary']}\t{traits}")
        return 0
    if args.choice in {None, "auto", "guess"}:
        text = ""
        name = ""
        if args.text_file:
            with open(args.text_file, encoding="utf-8") as handle:
                text = handle.read()
            name = os.path.basename(args.text_file)
        report = guess_layer(args.layer, text, purpose=args.purpose, name=name)
        if args.json:
            json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
            sys.stdout.write("\n")
        else:
            print(format_guess(args.layer, report, applied=False))
        return 0
    try:
        pack = load_pack(args.layer, args.choice)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    json.dump(pack, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
