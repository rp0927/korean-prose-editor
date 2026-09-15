#!/usr/bin/env python3
"""Export unreviewed worksheet rows and import agent edits.

Usage:
  python3 remaining.py export --outdir DIR
  python3 remaining.py import --outdir DIR --edits edits.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import document_integrity as integrity  # noqa: E402
import fill_worksheet as fill  # noqa: E402
import load_module as mods  # noqa: E402
import load_voice as voice_mod  # noqa: E402
import script_guard as scripts  # noqa: E402
import reassemble as rea  # noqa: E402
import segment as seg  # noqa: E402
import verify_consistency as vc  # noqa: E402

SEG_HEADER_RE = fill.SEG_HEADER_RE
DEFAULT_BATCH_SIZE = 40
BATCH_NAME_RE = re.compile(r"^remaining-\d{3}\.json$")
UNSAFE_FIELD_BREAKS = frozenset("\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029")
UNSAFE_WORKSHEET_BREAKS = UNSAFE_FIELD_BREAKS - frozenset("\r\n")
EDIT_FIELDS = frozenset({"idx", "yun", "rule", "purpose"})


def _unsafe_control(text: str, *, worksheet: bool = False) -> str | None:
    """Return the first control that cannot appear in an editable field."""
    allowed = "\t\r\n" if worksheet else ""
    for character in text:
        if character in allowed:
            continue
        if character in UNSAFE_FIELD_BREAKS or unicodedata.category(character) in {"Cc", "Cf", "Zl", "Zp"}:
            return character
    return None


def _reject_symlink(path: str) -> None:
    if os.path.lexists(path) and os.path.islink(path):
        raise ValueError(f"심볼릭 링크 경로에는 기록할 수 없습니다: {path}")


def _atomic_text(path: str, content: str) -> None:
    """Replace one regular destination without following a destination link."""
    destination = os.path.abspath(path)
    directory = os.path.dirname(destination)
    if os.path.islink(directory):
        raise ValueError(f"심볼릭 링크 디렉터리에는 기록할 수 없습니다: {directory}")
    os.makedirs(directory, exist_ok=True)
    _reject_symlink(destination)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".remaining-", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        _reject_symlink(destination)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _atomic_json(path: str, data) -> None:
    _atomic_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def parse_rows(text: str) -> list[dict]:
    if any(character in text for character in UNSAFE_WORKSHEET_BREAKS) or _unsafe_control(
        text, worksheet=True
    ):
        raise ValueError("작업표 필드에 허용되지 않는 제어 또는 줄 구분 문자가 있습니다")
    rows: list[dict] = []
    cur: dict | None = None

    def commit() -> None:
        if cur and cur.get("kind") == "prose":
            rows.append(cur)

    for line in text.split("\n"):
        header = SEG_HEADER_RE.search(line)
        if header:
            commit()
            cur = {
                "idx": int(header.group(1)),
                "kind": header.group(2),
                "original": "",
                "hint": "",
                "yun": "",
                "rule": "",
                "multiline": "multiline=yes" in (header.group("meta") or ""),
            }
            continue
        if not cur or cur["kind"] != "prose":
            continue
        if line.startswith("원문:"):
            cur["original"] = line[len("원문:"):].strip()
        elif line.startswith("힌트:"):
            cur["hint"] = line[len("힌트:"):].strip()
        elif line.startswith("윤문:"):
            cur["yun"] = line[len("윤문:"):].strip()
        elif line.startswith("규칙:"):
            cur["rule"] = line[len("규칙:"):].strip()
    commit()
    return rows


def is_unreviewed(row: dict) -> bool:
    return not row.get("yun") and not row.get("rule")


def _content_hits(report: dict) -> list[str]:
    return [hit for hit in (report.get("hits") or []) if hit != "목적대응"]


def needs_edit(
    row: dict,
    *,
    ending_mismatch: bool,
    grammar: dict,
    expression: dict,
    contract: dict,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if row.get("hint"):
        reasons.append(f"힌트 {row['hint']}")
    if ending_mismatch:
        reasons.append("종결 불일치")
    selected_voice = contract.get("voice")
    selected_grammar = contract.get("grammar")
    selected_expression = contract.get("expression")
    if selected_voice:
        reasons.append(f"계약 어투 {selected_voice}")
    if selected_grammar == "strict":
        reasons.append("계약 맞춤법 strict")
    if selected_expression in {"humanize", "tighten"}:
        reasons.append(f"계약 표현 {selected_expression}")
    if grammar.get("id") == "strict" and _content_hits(grammar):
        reasons.append("문장 맞춤법 단서")
    if expression.get("id") in {"humanize", "tighten"} and _content_hits(expression):
        reasons.append(f"문장 표현 단서 {expression['id']}")
    return bool(reasons), reasons


def _clear_batches(outdir: str) -> None:
    for name in os.listdir(outdir):
        if BATCH_NAME_RE.match(name):
            path = os.path.join(outdir, name)
            _reject_symlink(path)
            os.remove(path)


def write_batches(outdir: str, payload: dict, batch_size: int) -> list[str]:
    items = payload.get("items") or []
    if batch_size <= 0 or len(items) <= batch_size:
        return []
    total = (len(items) + batch_size - 1) // batch_size
    paths: list[str] = []
    for start in range(0, len(items), batch_size):
        chunk = items[start:start + batch_size]
        n = start // batch_size + 1
        batch = {
            "purpose": payload.get("purpose"),
            "ending": payload.get("ending"),
            "voice": payload.get("voice"),
            "voice_label": payload.get("voice_label"),
            "voice_summary": payload.get("voice_summary"),
            "voice_traits": payload.get("voice_traits") or [],
            "grammar": payload.get("grammar"),
            "expression": payload.get("expression"),
            "format": payload.get("format"),
            "prompt": payload.get("prompt"),
            "avoid": payload.get("avoid") or [],
            "special": payload.get("special") or [],
            "do_not": payload.get("do_not") or [],
            "count": len(chunk),
            "batch": n,
            "batch_total": total,
            "items": chunk,
        }
        path = os.path.join(outdir, f"remaining-{n:03d}.json")
        _atomic_json(path, batch)
        paths.append(os.path.basename(path))
    return paths


def export_remaining(outdir: str, *, batch_size: int = DEFAULT_BATCH_SIZE) -> dict:
    worksheet = os.path.join(outdir, "worksheet.md")
    _reject_symlink(worksheet)
    with open(worksheet, encoding="utf-8") as handle:
        rows = parse_rows(handle.read())
    contract = {}
    contract_path = os.path.join(outdir, "contract.json")
    if os.path.isfile(contract_path):
        _reject_symlink(contract_path)
        with open(contract_path, encoding="utf-8") as handle:
            contract = json.load(handle)
    target = contract.get("ending")
    purpose = contract.get("purpose")
    items = []
    for row in rows:
        if not is_unreviewed(row):
            continue
        ending = vc.ending_style(row["original"])
        guess = voice_mod.guess_voice(row["original"], purpose=purpose)
        grammar = mods.guess_layer("grammar", row["original"], purpose=purpose)
        expression = mods.guess_layer("expression", row["original"], purpose=purpose)
        mismatch = bool(target and ending not in {target, "기타"})
        flagged, reasons = needs_edit(
            row,
            ending_mismatch=mismatch,
            grammar=grammar,
            expression=expression,
            contract=contract,
        )
        items.append({
            "idx": row["idx"],
            "original": row["original"],
            "hint": row["hint"],
            "ending": ending,
            "ending_mismatch": mismatch,
            "needs_edit": flagged,
            "needs_edit_reason": reasons,
            "voice_suggest": guess["id"],
            "voice_suggest_label": guess["label"],
            "voice_suggest_reason": guess["reason"],
            "voice_suggest_score": guess["score"],
            "grammar_suggest": grammar["id"],
            "expression_suggest": expression["id"],
        })
    source_path = os.path.join(outdir, "01_input.txt")
    source_text = ""
    if os.path.isfile(source_path):
        _reject_symlink(source_path)
        with open(source_path, encoding="utf-8") as handle:
            source_text = handle.read()
    elif items:
        source_text = "\n".join(item["original"] for item in items)
    integrity_report = integrity.scan_text(
        source_text,
        baseline=source_text,
        structure=contract.get("structure"),
    )
    payload = {
        "purpose": contract.get("purpose"),
        "ending": target,
        "voice": contract.get("voice"),
        "voice_label": contract.get("voice_label"),
        "voice_summary": contract.get("voice_summary"),
        "voice_traits": contract.get("voice_traits") or [],
        "grammar": contract.get("grammar"),
        "grammar_label": contract.get("grammar_label"),
        "expression": contract.get("expression"),
        "expression_label": contract.get("expression_label"),
        "format": contract.get("format"),
        "format_label": contract.get("format_label"),
        "prompt": contract.get("prompt"),
        "avoid": contract.get("avoid") or [],
        "special": contract.get("special") or [],
        "do_not": contract.get("do_not") or [],
        "integrity": {
            "fail": integrity_report["fail"],
            "warn": integrity_report["warn"],
            "counts": integrity_report["counts"],
            "completeness": integrity_report["completeness"],
            "oscillation": integrity_report["oscillation"],
        },
        "count": len(items),
        "needs_edit": sum(1 for item in items if item.get("needs_edit")),
        "items": items,
    }
    _clear_batches(outdir)
    out_path = os.path.join(outdir, "remaining.json")
    payload["batches"] = write_batches(outdir, payload, batch_size)
    _atomic_json(out_path, payload)
    return payload


def _validate_edits(items) -> list[dict]:
    if not isinstance(items, list):
        raise ValueError("edits의 items는 배열이어야 합니다")
    validated: list[dict] = []
    seen: set[int] = set()
    for position, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError(f"edits 항목 {position}은 객체여야 합니다")
        unknown = sorted(set(item) - EDIT_FIELDS)
        if unknown:
            raise ValueError(
                f"edits 항목 {position}에 알 수 없는 필드가 있습니다: {', '.join(unknown)}"
            )
        idx = item.get("idx")
        if isinstance(idx, bool) or not isinstance(idx, int) or idx <= 0:
            raise ValueError(f"edits 항목 {position}의 idx는 양의 정수여야 합니다")
        if idx in seen:
            raise ValueError(f"edits에 중복 idx가 있습니다: {idx}")
        seen.add(idx)
        for field in ("yun", "rule", "purpose"):
            value = item.get(field)
            if value is not None and not isinstance(value, str):
                raise ValueError(
                    f"edits 항목 {position}의 {field}는 문자열 또는 null이어야 합니다"
                )
        validated.append(item)
    return validated


def _load_edits(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        raw = handle.read().strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        # JSON Lines is accepted only when every non-empty line is one object.
        items = []
        for line_number, line in enumerate(raw.splitlines(), 1):
            if not line.strip():
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as line_exc:
                raise ValueError(
                    f"edits JSONL {line_number}행을 해석할 수 없습니다: {line_exc.msg}"
                ) from line_exc
        if not items:
            raise ValueError(f"edits JSON을 해석할 수 없습니다: {exc.msg}") from exc
        return _validate_edits(items)
    if isinstance(data, list):
        return _validate_edits(data)
    if isinstance(data, dict):
        if "items" in data:
            if set(data) != {"items"}:
                unknown = sorted(set(data) - {"items"})
                raise ValueError(
                    "items 컨테이너에 알 수 없는 필드가 있습니다: " + ", ".join(unknown)
                )
            return _validate_edits(data["items"])
        return _validate_edits([data])
    raise ValueError("edits 최상위 값은 배열 또는 객체여야 합니다")


def apply_edits(
    outdir: str,
    edits_path: str,
    *,
    overwrite: bool = False,
    allow_script: bool = False,
) -> dict:
    worksheet = os.path.join(outdir, "worksheet.md")
    _reject_symlink(worksheet)
    with open(worksheet, encoding="utf-8") as handle:
        text = handle.read()
    rows = {row["idx"]: row for row in parse_rows(text)}
    parsed = rea.parse_worksheet(text)
    updates: dict[int, tuple[str, str]] = {}
    skipped = 0
    errors: list[str] = []
    for edit in _load_edits(edits_path):
        idx = edit["idx"]
        if idx not in rows:
            errors.append(f"세그먼트 {idx} 없음")
            continue
        yun_now, rule_now = parsed.get(idx, ("", ""))
        if (yun_now or rule_now) and not overwrite:
            skipped += 1
            continue
        raw_yun = edit.get("yun")
        raw_rule = edit.get("rule")
        raw_purpose = edit.get("purpose")
        unsafe_field = False
        for field, value in (("yun", raw_yun), ("rule", raw_rule), ("purpose", raw_purpose)):
            if value and _unsafe_control(value):
                errors.append(f"세그먼트 {idx}: {field}에 제어 또는 줄 구분 문자를 쓸 수 없음")
                unsafe_field = True
                break
        if unsafe_field:
            continue
        yun = (raw_yun or "").strip()
        rule = (raw_rule or "").strip()
        if not yun and not rule:
            skipped += 1
            continue
        if re.search(r"<!--\s*SEG\s+", yun, re.IGNORECASE) or re.search(
            r"<!--\s*SEG\s+", rule, re.IGNORECASE
        ):
            errors.append(f"세그먼트 {idx}: 예약된 작업표 마커 사용")
            continue
        if yun:
            if rows[idx].get("multiline"):
                errors.append(
                    f"세그먼트 {idx}: 줄바꿈이 든 원문은 현재 작업표에서 윤문할 수 없음; "
                    "규칙에 변경없음을 기록하세요"
                )
                continue
            yun, script_hits = scripts.normalize_prose(yun)
            leaks = scripts.unexpected_runs(yun, rows[idx].get("original") or "")
            particles = scripts.particle_hits(yun, rows[idx].get("original") or "")
            if (leaks or particles) and not allow_script:
                shown = leaks[0].text if leaks else particles[0]
                kind = leaks[0].script if leaks else "CJK"
                errors.append(f"세그먼트 {idx}: 원문에 없는 {kind} '{shown}'")
                continue
            if script_hits:
                extra = ", ".join(script_hits)
                rule = f"{rule}, {extra}" if rule else extra
            protected = vc.check_preserved(
                rows[idx].get("original") or "",
                yun,
                allow_script_change=allow_script,
            )
            if protected:
                first = protected[0]
                detail = first.get("token", "등장 순서")
                errors.append(
                    f"세그먼트 {idx}: 원문 보존 항목 변경 "
                    f"({first['kind']} {detail})"
                )
                continue
            pieces = seg.segment(yun)
            prose = sum(1 for item in pieces if item["kind"] == "prose")
            structure = sum(1 for item in pieces if item["kind"] == "structure")
            if prose != 1 or structure:
                errors.append(f"세그먼트 {idx}: 윤문이 1문장이 아님")
                continue
        if not rule:
            rule = f"P-{edit.get('purpose')}" if edit.get("purpose") else "윤문"
        updates[idx] = (yun, rule)
    if errors:
        return {
            "applied": 0,
            "skipped": skipped,
            "errors": errors,
            "remaining_unreviewed": sum(1 for row in rows.values() if is_unreviewed(row)),
            "needs_edit": None,
        }
    if updates:
        new_text = fill._rewrite_worksheet(text, updates)
        _atomic_text(worksheet, new_text)
    remaining = export_remaining(outdir)
    return {
        "applied": len(updates),
        "skipped": skipped,
        "errors": errors,
        "remaining_unreviewed": remaining["count"],
        "needs_edit": remaining.get("needs_edit", 0),
    }


def stamp_clean(outdir: str) -> dict:
    """Mark unreviewed sentences without edit flags as 변경없음."""
    payload = export_remaining(outdir)
    edits = [
        {"idx": item["idx"], "rule": "변경없음"}
        for item in payload["items"]
        if not item.get("needs_edit")
    ]
    if not edits:
        remaining = export_remaining(outdir)
        return {
            "applied": 0,
            "skipped": 0,
            "errors": [],
            "remaining_unreviewed": remaining["count"],
            "needs_edit": remaining.get("needs_edit", 0),
        }
    path = os.path.join(outdir, "stamp-clean.json")
    _atomic_json(path, edits)
    return apply_edits(outdir, path)


def write_edit_prompt(outdir: str, payload: dict | None = None) -> str:
    """Write a local agent brief for filling remaining.json. No network call."""
    if payload is None:
        remaining_path = os.path.join(outdir, "remaining.json")
        _reject_symlink(remaining_path)
        with open(remaining_path, encoding="utf-8") as handle:
            payload = json.load(handle)
    targets = [item for item in payload.get("items") or [] if item.get("needs_edit")]
    if not targets:
        targets = list(payload.get("items") or [])
    lines = [
        "# 수정안 작성 안내",
        "",
        "이 파일은 로컬 안내다. 외부 모델로 문서를 보내지 않는다.",
        "워크시트 칸을 직접 고치지 말고, 아래 형식의 JSON만 만든다.",
        "",
        f"- 목적: {payload.get('purpose') or '없음'}",
        f"- 종결: {payload.get('ending') or '없음'}",
        f"- 표현: {payload.get('expression') or '없음'}",
        f"- 손볼 칸: {payload.get('needs_edit', 0)} / 미검토 {payload.get('count', 0)}",
        "",
        "## 지키거나 하지 말 것",
        "",
    ]
    shown = []
    for item in payload.get("do_not") or []:
        if item not in shown:
            lines.append(f"- {item}")
            shown.append(item)
    if payload.get("prompt"):
        lines.extend(["", "## 목적 지시", "", str(payload["prompt"]), ""])
    integrity_report = payload.get("integrity") or {}
    if integrity_report.get("completeness") or integrity_report.get("oscillation"):
        lines.extend(["## 문서 신호", ""])
        for item in integrity_report.get("completeness") or []:
            lines.append(f"- 완전성 {item.get('id')}: {item.get('excerpt')}")
        for item in integrity_report.get("oscillation") or []:
            lines.append(
                f"- 왔다갔다 {item.get('id')} [{item.get('topic')}]: "
                f"{item.get('pole_a')} ↔ {item.get('pole_b')}"
            )
        lines.append("")
    lines.extend(
        [
            "## 대상 문장",
            "",
        ]
    )
    for item in targets[:40]:
        reason = ", ".join(item.get("needs_edit_reason") or []) or "검토"
        lines.append(f"- `{item['idx']}` ({reason})")
        lines.append(f"  - 원문: {item.get('original')}")
        if item.get("hint"):
            lines.append(f"  - 힌트: {item['hint']}")
    if len(targets) > 40:
        rest = "아래 분할 파일" if payload.get("batches") else "remaining.json"
        lines.append(f"- … 외 {len(targets) - 40}건은 {rest}을 본다.")
    if payload.get("batches"):
        lines.extend([
            "",
            "## 분할 파일",
            "",
            "아래 파일을 하나씩 읽어 모든 idx를 검토한다. 위 문장은 미리보기이며 전체가 아니다.",
            "모든 분할 파일의 수정안을 하나의 edits.json에 모은 뒤 import를 한 번 실행한다.",
            "import 뒤에는 분할 파일 이름이 재배정되므로 이전 목록을 계속 따라가지 않는다.",
            "원래 idx를 유지하고, 중복·누락을 확인한 뒤 문서 전체 보존 검사를 마친다.",
        ])
        lines.extend(f"- `{name}`" for name in payload["batches"])
    lines.extend(
        [
            "",
            "## 제출 형식",
            "",
            "파일 이름은 `edits.json`으로 두고 `--mode import --edits`로 가져온다.",
            "고칠 게 없으면 `yun`을 비우고 `rule`에 `변경없음`을 적는다.",
            "",
            "```json",
            "[",
            '  {"idx": 3, "yun": "문장 하나.", "rule": "G-2"},',
            '  {"idx": 4, "rule": "변경없음"}',
            "]",
            "```",
            "",
        ]
    )
    path = os.path.join(outdir, "remaining-prompt.md")
    _atomic_text(path, "\n".join(lines))
    return path


def write_summary(outdir: str) -> dict:
    worksheet = os.path.join(outdir, "worksheet.md")
    segments_path = os.path.join(outdir, "segments.json")
    _reject_symlink(worksheet)
    _reject_symlink(segments_path)
    with open(worksheet, encoding="utf-8") as handle:
        parsed = rea.parse_worksheet(handle.read())
    with open(segments_path, encoding="utf-8") as handle:
        segments = json.load(handle)["segments"]
    changes = []
    kept = 0
    changed_units = 0
    compared_units = 0
    for item in segments:
        if item["kind"] != "prose":
            continue
        yun, rule = parsed.get(item["idx"], ("", ""))
        new_core = yun or item["core"]
        changed_extent, compared_extent = rea._difference_units(item["core"], new_core)
        changed_units += changed_extent
        compared_units += compared_extent
        if new_core != item["core"]:
            changes.append({
                "idx": item["idx"],
                "before": item["core"],
                "after": new_core,
                "rule": rule,
            })
        else:
            kept += 1
    contract = {}
    contract_path = os.path.join(outdir, "contract.json")
    if os.path.isfile(contract_path):
        _reject_symlink(contract_path)
        with open(contract_path, encoding="utf-8") as handle:
            contract = json.load(handle)
    summary = {
        "purpose": contract.get("purpose"),
        "ending": contract.get("ending"),
        "voice": contract.get("voice"),
        "voice_label": contract.get("voice_label"),
        "prose": kept + len(changes),
        "changed": len(changes),
        "unchanged": kept,
        "changed_units": changed_units,
        "compared_units": compared_units,
        "change_ratio": changed_units / compared_units if compared_units else 0.0,
        "changes": changes,
    }
    write_path = os.path.join(outdir, "changes.json")
    _atomic_json(write_path, summary)
    md_path = os.path.join(outdir, "summary.md")
    lines = [
        "# 윤문 요약",
        "",
        f"- 목적: {summary['purpose'] or '없음'}",
        f"- 종결: {summary['ending'] or '없음'}",
        f"- 어투: {summary.get('voice_label') or summary.get('voice') or '없음'}",
        f"- 문장: {summary['prose']} · 변경 {summary['changed']} · 유지 {summary['unchanged']}",
        f"- 변경률: {summary['change_ratio']:.1%} "
        f"({summary['changed_units']}/{summary['compared_units']} 문자 단위)",
        "",
    ]
    integrity_path = os.path.join(outdir, "integrity.json")
    if os.path.isfile(integrity_path):
        _reject_symlink(integrity_path)
        with open(integrity_path, encoding="utf-8") as handle:
            integrity_report = json.load(handle)
        summary["integrity"] = {
            "fail": integrity_report.get("fail"),
            "warn": integrity_report.get("warn"),
            "counts": integrity_report.get("counts") or {},
        }
        lines.append(
            f"- 완전성: {summary['integrity']['counts'].get('completeness', 0)}건 · "
            f"왔다갔다: {summary['integrity']['counts'].get('oscillation', 0)}건"
        )
        lines.append("")
    if changes:
        lines.append("## 변경")
        lines.append("")
        for item in changes[:80]:
            lines.append(f"- `{item['idx']}` {item['rule'] or '—'}")
            lines.append(f"  - 전: {item['before']}")
            lines.append(f"  - 후: {item['after']}")
        if len(changes) > 80:
            lines.append(f"- … 외 {len(changes) - 80}건")
        lines.append("")
    _atomic_text(md_path, "\n".join(lines))
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="미검토 문장 보내기/받기")
    ap.add_argument("action", choices=("export", "import", "summary", "stamp-clean"))
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--edits", default=None)
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    ap.add_argument("--emit-prompt", action="store_true")
    args = ap.parse_args(argv)
    outdir = os.path.abspath(args.outdir)
    if args.action == "export":
        payload = export_remaining(outdir, batch_size=args.batch_size)
        print(
            f"remaining {payload['count']} · 손볼 칸 {payload.get('needs_edit', 0)} → "
            f"{os.path.join(outdir, 'remaining.json')}"
        )
        if payload.get("batches"):
            print(f"  배치 {len(payload['batches'])}개 (size {args.batch_size})")
        if args.emit_prompt:
            print(f"  프롬프트 {write_edit_prompt(outdir, payload)}")
        return 0
    if args.action == "stamp-clean":
        result = stamp_clean(outdir)
        print(
            f"유지 스탬프 {result['applied']} · 손볼 칸 {result.get('needs_edit', 0)} · "
            f"미검토 {result['remaining_unreviewed']}"
        )
        return 2 if result["errors"] else 0
    if args.action == "summary":
        summary = write_summary(outdir)
        print(f"변경 {summary['changed']}건 → {os.path.join(outdir, 'summary.md')}")
        return 0
    if not args.edits:
        print("오류: import는 --edits 가 필요합니다.", file=sys.stderr)
        return 2
    try:
        result = apply_edits(outdir, args.edits, overwrite=args.overwrite)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    print(
        f"반영 {result['applied']} · 건너뜀 {result['skipped']} · "
        f"미검토 {result['remaining_unreviewed']}"
    )
    for err in result["errors"]:
        print(f"  오류: {err}", file=sys.stderr)
    return 2 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
