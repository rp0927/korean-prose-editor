#!/usr/bin/env python3
"""In-process Korean prose pipeline.

Run modifier:
  --new-run      allocate YYYY-MM-DD-NNN and copy the input

Modes:
  prepare        segment + scan + deterministic fill; write remaining.json
  remaining      rewrite remaining.json from the current worksheet
  import         apply agent edits JSON/JSONL into worksheet.md
  deterministic  prepare, stamp remaining 변경없음, then finish
  finish         reassemble + consistency + gate + purpose + summary
  summary        write changes.json / summary.md only
  status         print run dir state

Usage:
  python3 run_copyedit.py INPUT --new-run [--purpose editorial]
  python3 run_copyedit.py INPUT --outdir DIR --mode prepare --purpose auto --emit-prompt
  python3 run_copyedit.py --outdir DIR --mode remaining [--emit-prompt]
  python3 run_copyedit.py --outdir DIR --mode import --edits edits.json
  python3 run_copyedit.py --outdir DIR --mode finish
  python3 run_copyedit.py --outdir DIR --mode status
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
import uuid
from datetime import date

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(SCRIPTS)
sys.path.insert(0, SCRIPTS)

import check_purpose as purpose_check  # noqa: E402
import document_integrity as integrity  # noqa: E402
import fill_worksheet as fill  # noqa: E402
import draft_outline as draft  # noqa: E402
import load_module as mods  # noqa: E402
import load_purpose as purpose  # noqa: E402
import load_voice as voice_mod  # noqa: E402
import reassemble as rea  # noqa: E402
import remaining as rem  # noqa: E402
import scan as scan_mod  # noqa: E402
import script_guard as scripts  # noqa: E402
import segment as seg  # noqa: E402
import style_lint_core as lint  # noqa: E402
import verify_consistency as vc  # noqa: E402


STATE_JSON_NAMES = (
    "contract.json",
    "segments.json",
    "progress.json",
    "remaining.json",
    "voice_suggest.json",
    "module_suggest.json",
    "slots.json",
    "pipeline.json",
    "changes.json",
    "script_audit.json",
)
FINISH_ARTIFACTS = (
    "final.md",
    "summary.md",
    "changes.json",
    "script_audit.json",
    "integrity.json",
)
ACTIVE_MUTATION_STAGES = frozenset(
    {
        "new-run",
        "preparing",
        "source-snapshot",
        "stamp-cleaning",
        "importing",
        "importing-slots",
        "drafting",
        "finishing",
    }
)


def _reject_symlink(path: str) -> None:
    if os.path.lexists(path) and os.path.islink(path):
        raise ValueError(f"심볼릭 링크 경로는 사용할 수 없습니다: {path}")


def _ensure_directory(path: str, *, create: bool = False) -> str:
    directory = os.path.abspath(path)
    if os.path.lexists(directory):
        _reject_symlink(directory)
        if not os.path.isdir(directory):
            raise ValueError(f"디렉터리가 아닙니다: {directory}")
    elif create:
        os.makedirs(directory, exist_ok=False)
    else:
        raise ValueError(f"run 디렉터리가 없습니다: {directory}")
    return directory


def _validate_run_paths(outdir: str, *, create: bool = False) -> str:
    directory = _ensure_directory(outdir, create=create)
    for name in os.listdir(directory):
        _reject_symlink(os.path.join(directory, name))
    return directory


def _atomic_bytes(path: str, content: bytes) -> None:
    destination = os.path.abspath(path)
    directory = os.path.dirname(destination)
    _ensure_directory(directory)
    _reject_symlink(destination)
    descriptor, temporary = tempfile.mkstemp(prefix=".run-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        _reject_symlink(destination)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _atomic_text(path: str, content: str) -> None:
    _atomic_bytes(path, content.encode("utf-8"))


def _read_json(path: str, *, require_object: bool = False):
    _reject_symlink(path)
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if require_object and not isinstance(data, dict):
        raise ValueError(f"JSON 객체가 필요합니다: {path}")
    return data


def _validate_state_json(outdir: str) -> None:
    for name in STATE_JSON_NAMES:
        path = os.path.join(outdir, name)
        if os.path.isfile(path):
            _read_json(path, require_object=(name != "slots.json"))


class RunLock:
    """One-process advisory lock. Existing locks are never removed automatically."""

    def __init__(self, outdir: str):
        self.path = os.path.join(outdir, ".run.lock")
        self.token = uuid.uuid4().hex
        self.acquired = False

    def __enter__(self):
        _reject_symlink(self.path)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(self.path, flags, 0o600)
        except FileExistsError as exc:
            detail = ""
            try:
                holder = _read_json(self.path, require_object=True)
                detail = f" (pid {holder.get('pid')})" if holder.get("pid") else ""
            except (OSError, ValueError, json.JSONDecodeError):
                pass
            raise ValueError(
                f"run이 다른 작업에서 사용 중이거나 잠금이 남아 있습니다{detail}: "
                f"{self.path} — 자동으로 지우지 않습니다"
            ) from exc
        payload = {
            "pid": os.getpid(),
            "token": self.token,
            "created_unix_ns": time.time_ns(),
        }
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
                json.dump(payload, handle, ensure_ascii=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            if os.path.isfile(self.path):
                os.unlink(self.path)
            raise
        self.acquired = True
        return self

    def __exit__(self, exc_type, exc, traceback):
        if not self.acquired:
            return False
        try:
            holder = _read_json(self.path, require_object=True)
            if holder.get("token") == self.token:
                os.unlink(self.path)
        except (OSError, ValueError, json.JSONDecodeError):
            # Do not remove a file that might have been replaced by another process.
            pass
        self.acquired = False
        return False

def runs_root() -> str:
    env = os.environ.get("KOREAN_PROSE_RUNS_ROOT")
    if env:
        return env
    return os.path.join(SKILL, "_workspace")


def next_run_dir(root: str | None = None) -> str:
    """Atomically reserve and return the next dated run directory."""
    root = os.path.abspath(root or runs_root())
    if os.path.lexists(root):
        _ensure_directory(root)
    else:
        os.makedirs(root, exist_ok=False)
    today = date.today().strftime("%Y-%m-%d")
    n = 1
    while True:
        path = os.path.join(root, f"{today}-{n:03d}")
        try:
            os.mkdir(path)
            return path
        except FileExistsError:
            n += 1


def write_json(path: str, data) -> None:
    _atomic_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def write_pipeline(outdir: str, *, remove_fields=(), **fields) -> dict:
    path = os.path.join(outdir, "pipeline.json")
    state = {}
    if os.path.isfile(path):
        state = _read_json(path, require_object=True)
    for field in remove_fields:
        state.pop(field, None)
    state.update(fields)
    write_json(path, state)
    return state


def _snapshot_source(input_path: str, outdir: str) -> tuple[str, str]:
    """Store the immutable UTF-8 source snapshot and return path plus SHA-256."""
    source = os.path.abspath(input_path)
    if not os.path.isfile(source):
        raise ValueError(f"입력 파일을 찾을 수 없습니다: {input_path}")
    with open(source, "rb") as handle:
        content = handle.read()
    try:
        content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"입력 파일은 UTF-8이어야 합니다: {input_path}") from exc
    destination = os.path.join(outdir, "01_input.txt")
    _reject_symlink(destination)
    same_file = os.path.abspath(source) == os.path.abspath(destination)
    if not same_file and os.path.isfile(destination):
        try:
            same_file = os.path.samefile(source, destination)
        except OSError:
            same_file = False
    if not same_file:
        _atomic_bytes(destination, content)
    digest = hashlib.sha256(content).hexdigest()
    return destination, digest


def _verify_source_snapshot(outdir: str) -> tuple[str, str]:
    """Verify manifest hash and exact UTF-8 bytes reconstructed from segments."""
    source_path = os.path.join(outdir, "01_input.txt")
    segments_path = os.path.join(outdir, "segments.json")
    pipeline_path = os.path.join(outdir, "pipeline.json")
    for path in (source_path, segments_path, pipeline_path):
        _reject_symlink(path)
        if not os.path.isfile(path):
            raise ValueError(f"finish에 필요한 파일이 없습니다: {os.path.basename(path)}")
    with open(source_path, "rb") as handle:
        source_bytes = handle.read()
    try:
        source_text = source_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("01_input.txt가 올바른 UTF-8이 아닙니다") from exc
    segments_payload = _read_json(segments_path, require_object=True)
    records = segments_payload.get("segments")
    if not isinstance(records, list):
        raise ValueError("segments.json에 segments 배열이 없습니다")
    try:
        reconstructed = seg.reconstruct(records)
    except (KeyError, TypeError) as exc:
        raise ValueError("segments.json을 복원할 수 없습니다") from exc
    if reconstructed.encode("utf-8") != source_bytes or reconstructed != source_text:
        raise ValueError("segments.json 복원 결과가 01_input.txt와 바이트 단위로 다릅니다")
    digest = hashlib.sha256(source_bytes).hexdigest()
    pipeline = _read_json(pipeline_path, require_object=True)
    expected = pipeline.get("source_sha256")
    if not isinstance(expected, str) or len(expected) != 64:
        raise ValueError("pipeline.json에 source_sha256이 없습니다")
    if expected != digest:
        raise ValueError("01_input.txt SHA-256이 pipeline.json 기록과 다릅니다")
    return source_path, digest


def _quarantine_finish_artifacts(outdir: str) -> str | None:
    present = []
    for name in FINISH_ARTIFACTS:
        path = os.path.join(outdir, name)
        if os.path.lexists(path):
            _reject_symlink(path)
            present.append((name, path))
    if not present:
        return None
    root = os.path.join(outdir, ".previous-finish")
    if os.path.lexists(root):
        _reject_symlink(root)
        if not os.path.isdir(root):
            raise ValueError(f"이전 finish 보관 경로가 디렉터리가 아닙니다: {root}")
    else:
        os.mkdir(root)
    while True:
        destination = os.path.join(root, f"attempt-{time.time_ns()}")
        try:
            os.mkdir(destination)
            break
        except FileExistsError:
            continue
    for name, source in present:
        os.replace(source, os.path.join(destination, name))
    return destination


def _copy_regular_file(source: str, destination: str) -> None:
    _reject_symlink(source)
    if not os.path.isfile(source):
        return
    with open(source, "rb") as handle:
        _atomic_bytes(destination, handle.read())


def _draft_build_atomic(outdir: str, format_id: str | None = None) -> dict:
    """Build draft files in an isolated directory, then commit each output."""
    for name in ("slots.json", "outline.md", "draft.md"):
        _reject_symlink(os.path.join(outdir, name))
    with tempfile.TemporaryDirectory(prefix=".draft-stage-", dir=outdir) as staging:
        for name in ("contract.json", "01_input.txt", "notes.md"):
            _copy_regular_file(os.path.join(outdir, name), os.path.join(staging, name))
        result = draft.build(staging, format_id=format_id)
        for name in ("slots.json", "outline.md", "draft.md"):
            _copy_regular_file(os.path.join(staging, name), os.path.join(outdir, name))
    return result


def _draft_apply_slots_atomic(outdir: str, slots_path: str | None = None) -> dict:
    for name in ("slots.json", "outline.md", "draft.md"):
        _reject_symlink(os.path.join(outdir, name))
    source_slots = slots_path or os.path.join(outdir, "slots.json")
    with tempfile.TemporaryDirectory(prefix=".draft-stage-", dir=outdir) as staging:
        _copy_regular_file(os.path.join(outdir, "contract.json"), os.path.join(staging, "contract.json"))
        _copy_regular_file(source_slots, os.path.join(staging, "slots.json"))
        result = draft.apply_slots(staging, os.path.join(staging, "slots.json"))
        for name in ("slots.json", "outline.md", "draft.md"):
            _copy_regular_file(os.path.join(staging, name), os.path.join(outdir, name))
    return result


def _begin_mutation(outdir: str, stage: str) -> str:
    """Invalidate the visible finish result before changing this run."""
    generation = uuid.uuid4().hex
    pipeline_path = os.path.join(outdir, "pipeline.json")
    prior = _read_json(pipeline_path, require_object=True) if os.path.isfile(pipeline_path) else {}
    previous = _quarantine_finish_artifacts(outdir)
    previous_finish = (
        os.path.relpath(previous, outdir)
        if previous
        else prior.get("previous_finish")
    )
    write_pipeline(
        outdir,
        remove_fields=("final", "purpose", "summary", "error", "exit_code"),
        stage=stage,
        generation=generation,
        previous_finish=previous_finish,
    )
    return generation


def _record_active_failure(outdir: str, code: int, error: str) -> bool:
    """Record a failed transition without changing an idle or completed run."""
    path = os.path.join(outdir, "pipeline.json")
    try:
        if not os.path.isfile(path):
            return False
        state = _read_json(path, require_object=True)
        if state.get("stage") not in ACTIVE_MUTATION_STAGES:
            return False
        write_pipeline(
            outdir,
            stage="failed",
            exit_code=code,
            error=error,
        )
        return True
    except (OSError, ValueError, json.JSONDecodeError, UnicodeError):
        return False


def save_contract(
    input_path: str,
    outdir: str,
    purpose_id: str,
    *,
    voice: str | None = None,
    grammar: str | None = None,
    expression: str | None = None,
    format_id: str | None = None,
) -> dict:
    with open(input_path, encoding="utf-8") as handle:
        text = handle.read()
    name = os.path.basename(input_path)
    contract = purpose.build_contract(purpose_id, text=text, name=name)
    contract = voice_mod.apply_voice(
        contract,
        voice if voice is not None else "auto",
        text=text,
        name=name,
    )
    contract = mods.apply_all(
        contract,
        {
            "grammar": grammar if grammar is not None else "auto",
            "expression": expression if expression is not None else "auto",
            "format": format_id if format_id is not None else "auto",
        },
        text=text,
        name=name,
    )
    purpose.write_contract(contract, os.path.join(outdir, "contract.json"))
    reports = {
        "voice": contract.get("voice_report") or {},
        "grammar": contract.get("grammar_report") or {},
        "expression": contract.get("expression_report") or {},
        "format": contract.get("format_report") or {},
    }
    write_json(os.path.join(outdir, "voice_suggest.json"), reports["voice"])
    write_json(os.path.join(outdir, "module_suggest.json"), reports)
    line = (
        f"목적 {contract['purpose']} · 종결 {contract['ending']} · "
        f"{contract['guess_reason']}"
    )
    for layer_id, label_key in (
        ("voice", "voice_label"),
        ("grammar", "grammar_label"),
        ("expression", "expression_label"),
        ("format", "format_label"),
    ):
        if contract.get(layer_id):
            line += f" · {contract[layer_id]} ({contract.get(label_key)})"
    print(line)
    choices = {
        "voice": voice if voice is not None else "auto",
        "grammar": grammar if grammar is not None else "auto",
        "expression": expression if expression is not None else "auto",
        "format": format_id if format_id is not None else "auto",
    }
    labels = {"voice": "어투", "grammar": "맞춤법", "expression": "표현", "format": "형식"}
    for layer_id in ("voice", "grammar", "expression", "format"):
        selected = contract.get(layer_id)
        selected_label = contract.get(f"{layer_id}_label")
        choice = (choices[layer_id] or "").strip().lower().replace("_", "-")
        explicit = choice not in {"", "auto"}
        if selected:
            print(f"{labels[layer_id]} 적용: {selected} ({selected_label})")
        else:
            print(f"{labels[layer_id]} 적용: 없음")
        if explicit:
            if layer_id == "voice":
                print(voice_mod.format_guess(reports[layer_id], applied=False))
            else:
                print(mods.format_guess(layer_id, reports[layer_id], applied=False))
    return contract


def prepare(
    input_path: str,
    outdir: str,
    *,
    mark_rest_unchanged: bool = False,
    emit_prompt: bool = False,
) -> int:
    source_path, source_sha256 = _snapshot_source(input_path, outdir)
    write_pipeline(
        outdir,
        stage="source-snapshot",
        input="01_input.txt",
        source_sha256=source_sha256,
    )
    for name in ("segments.json", "worksheet.md", "progress.json", "remaining.json"):
        _reject_symlink(os.path.join(outdir, name))
    rc = seg.main([source_path, "--outdir", outdir])
    if rc:
        return rc
    worksheet = os.path.join(outdir, "worksheet.md")
    rc = scan_mod.main([worksheet])
    if rc:
        return rc
    skip_deterministic = False
    contract_path = os.path.join(outdir, "contract.json")
    if os.path.isfile(contract_path):
        with open(contract_path, encoding="utf-8") as handle:
            apply = json.load(handle).get("grammar_apply") or {}
        skip_deterministic = apply.get("deterministic") is False
    with open(worksheet, encoding="utf-8") as handle:
        filled, progress = fill.fill_worksheet(
            handle.read(),
            mark_rest_unchanged=mark_rest_unchanged,
            skip_deterministic=skip_deterministic,
        )
    _atomic_text(worksheet, filled)
    write_json(os.path.join(outdir, "progress.json"), progress)
    remaining = rem.export_remaining(outdir)
    progress["remaining_unreviewed"] = remaining["count"]
    write_json(os.path.join(outdir, "progress.json"), progress)
    print(
        "1차 채움: "
        f"자동 {progress['auto_fixed']} · "
        f"변경없음 {progress['stamped_unchanged']} · "
        f"기존 {progress['already_reviewed']} · "
        f"미검토 {remaining['count']} · 손볼 칸 {remaining.get('needs_edit', 0)}"
    )
    if remaining.get("batches"):
        print(f"remaining 배치 {len(remaining['batches'])}개")
    contract_path = os.path.join(outdir, "contract.json")
    if not os.path.isfile(os.path.join(outdir, "voice_suggest.json")):
        purpose_id = None
        if os.path.isfile(contract_path):
            purpose_id = _read_json(contract_path, require_object=True).get("purpose")
        with open(source_path, encoding="utf-8") as handle:
            report = voice_mod.guess_voice(
                handle.read(),
                purpose=purpose_id,
                name=os.path.basename(source_path),
            )
        write_json(os.path.join(outdir, "voice_suggest.json"), {
            "id": report["id"],
            "label": report["label"],
            "score": report["score"],
            "reason": report["reason"],
            "alternatives": report["alternatives"],
        })
        print(voice_mod.format_guess(report, applied=False))
    suggest_counts: dict[str, int] = {}
    for item in remaining.get("items") or []:
        key = item.get("voice_suggest") or "없음"
        suggest_counts[key] = suggest_counts.get(key, 0) + 1
    if suggest_counts:
        bits = [f"{name} {count}" for name, count in sorted(suggest_counts.items(), key=lambda kv: (-kv[1], kv[0]))]
        print("문장 어투 제안: " + ", ".join(bits))
    if emit_prompt:
        prompt_path = rem.write_edit_prompt(outdir, remaining)
        print(f"  프롬프트 {prompt_path}")
    write_pipeline(
        outdir,
        stage="prepare" if not mark_rest_unchanged else "deterministic-prepare",
        input="01_input.txt",
        source_sha256=source_sha256,
        progress=progress,
        remaining=remaining["count"],
        remaining_batches=len(remaining.get("batches") or []),
    )
    return 0


def run_gate(path: str, *, source_path: str | None = None) -> int:
    patterns = lint.load_registry()
    findings = lint.scan_file(path, patterns)
    baseline = lint.scan_file(source_path, patterns) if source_path else []
    existing = {}
    for item in baseline:
        if item["severity"] != "HARD":
            continue
        key = (item["id"], item["text"])
        existing[key] = existing.get(key, 0) + 1
    introduced = []
    for item in findings:
        if item["severity"] != "HARD":
            introduced.append(item)
            continue
        key = (item["id"], item["text"])
        if existing.get(key, 0):
            existing[key] -= 1
            item = dict(item)
            item["severity"] = "BASELINE"
        introduced.append(item)
    findings = introduced
    counts = {"HARD": 0, "SOFT": 0, "MONITOR": 0}
    for item in findings:
        counts[item["severity"]] = counts.get(item["severity"], 0) + 1
    print(
        f"문체 게이트: HARD={counts['HARD']} SOFT={counts['SOFT']} "
        f"MONITOR={counts['MONITOR']} BASELINE={counts.get('BASELINE', 0)} · {path}"
    )
    return 1 if counts["HARD"] else 0


def _source_text(outdir: str) -> str:
    for name in ("01_input.txt", "segments.json"):
        path = os.path.join(outdir, name)
        if not os.path.isfile(path):
            continue
        if name.endswith(".json"):
            with open(path, encoding="utf-8") as handle:
                segments = json.load(handle).get("segments") or []
            return "".join(
                item.get("core") or item.get("raw") or ""
                for item in segments
            )
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    return ""


def audit_scripts(
    outdir: str,
    *,
    allow: bool = False,
    target_path: str | None = None,
) -> int:
    final = target_path or os.path.join(outdir, "final.md")
    if not os.path.isfile(final):
        return 0
    with open(final, encoding="utf-8") as handle:
        target = handle.read()
    records = seg.segment(target)
    normalized_records = []
    normalization_rules: list[str] = []
    for record in records:
        updated = dict(record)
        if record.get("kind") == "prose":
            updated["core"], found = scripts.normalize_prose(record.get("core", ""))
            for rule in found:
                if rule not in normalization_rules:
                    normalization_rules.append(rule)
        normalized_records.append(updated)
    normalized = seg.reconstruct(normalized_records)
    normalized_view = seg.segment(normalized)
    structure_before = [
        record.get("raw", "") for record in records if record.get("kind") == "structure"
    ]
    structure_after = [
        record.get("raw", "")
        for record in normalized_view
        if record.get("kind") == "structure"
    ]
    prose_before = sum(record.get("kind") == "prose" for record in records)
    prose_after = sum(record.get("kind") == "prose" for record in normalized_view)
    structure_preserved = structure_before == structure_after and prose_before == prose_after
    report = scripts.audit(normalized, _source_text(outdir), normalize_target=False)
    report["normalized"] = normalized
    report["changed"] = normalized != target
    report["rules"] = normalization_rules
    report["structure_preserved"] = structure_preserved
    report["ok"] = report["ok"] and structure_preserved
    if report["changed"] and report["ok"]:
        _atomic_text(final, normalized)
        print(
            "글자 정규화: "
            + ", ".join(report["rules"])
            + f" · {final}"
        )
    write_json(
        os.path.join(outdir, "script_audit.json"),
        {
            "ok": report["ok"],
            "rules": report["rules"],
            "unexpected": report["unexpected"],
            "particles": report["particles"],
            "structure_preserved": report["structure_preserved"],
        },
    )
    if report["ok"]:
        print("글자 감사: 원문에 없는 이질 글자 없음")
        return 0
    print(
        f"글자 감사: 새 글자 {len(report['unexpected'])} · "
        f"조사 {len(report['particles'])}",
        file=sys.stderr,
    )
    if report["unexpected"]:
        print("  " + scripts.format_leaks(report["unexpected"]), file=sys.stderr)
    if report["particles"]:
        print("  조사: " + ", ".join(report["particles"]), file=sys.stderr)
    if not report["structure_preserved"]:
        print("  정규화가 문서 구조 또는 문장 수를 바꿉니다.", file=sys.stderr)
        return 5
    if allow:
        print("  --allow-script 로 통과", file=sys.stderr)
        return 0
    return 5


def _candidate_ending_report(candidate: str, contract: dict) -> dict:
    with open(candidate, encoding="utf-8") as handle:
        cores = vc.prose_cores(handle.read())
    eligible = []
    for core in cores:
        stripped = core.strip()
        quote_spans = scripts.quote_spans(stripped)
        whole_quote = bool(
            quote_spans
            and quote_spans[0][0] == 0
            and quote_spans[0][1] >= len(stripped.rstrip(".?!…。"))
        )
        style = vc.ending_style(core)
        if not whole_quote and style != "기타":
            eligible.append(core)
    styles = [vc.ending_style(core) for core in eligible]
    observed = vc.check_endings(eligible)
    target = contract.get("ending")
    counts = dict(observed.get("counts") or {})
    counts["기타"] = sum(vc.ending_style(core) == "기타" for core in cores)
    mismatched = sum(style != target for style in styles) if target else 0
    return {
        "target": target,
        "observed_dominant": observed.get("dominant"),
        "counts": counts,
        "mismatched": mismatched,
        "explicit": contract.get("guessed") is False,
    }


def finish(outdir: str, *, warn_only_consistency: bool = False, allow_script: bool = False) -> int:
    segments = os.path.join(outdir, "segments.json")
    worksheet = os.path.join(outdir, "worksheet.md")
    final = os.path.join(outdir, "final.md")
    candidate = os.path.join(outdir, ".final-candidate.md")
    contract_path = os.path.join(outdir, "contract.json")
    attempt_id = uuid.uuid4().hex

    def fail(code: int, error: str | None = None) -> int:
        pipeline = _read_json(
            os.path.join(outdir, "pipeline.json"),
            require_object=True,
        )
        failure_artifacts = _quarantine_finish_artifacts(outdir)
        write_pipeline(
            outdir,
            stage="failed",
            exit_code=code,
            finish_attempt=attempt_id,
            error=error,
            previous_finish=pipeline.get("previous_finish"),
            failure_artifacts=(
                os.path.relpath(failure_artifacts, outdir)
                if failure_artifacts
                else pipeline.get("failure_artifacts")
            ),
        )
        return code

    try:
        _validate_state_json(outdir)
        _reject_symlink(candidate)
        pipeline = _read_json(
            os.path.join(outdir, "pipeline.json"),
            require_object=True,
        )
        previous = _quarantine_finish_artifacts(outdir)
        write_pipeline(
            outdir,
            remove_fields=("final", "purpose", "summary", "error", "exit_code", "failure_artifacts"),
            stage="finishing",
            finish_attempt=attempt_id,
            previous_finish=(
                os.path.relpath(previous, outdir)
                if previous
                else pipeline.get("previous_finish")
            ),
        )
        source_path, _digest = _verify_source_snapshot(outdir)
        rc = rea.main([segments, worksheet, "--out", candidate])
        if rc:
            return fail(rc, "재조립 실패")
        rc = audit_scripts(outdir, allow=allow_script, target_path=candidate)
        if rc:
            return fail(rc, "글자 감사 실패")
        contract = {}
        consistency = [candidate, "--before", source_path]
        if os.path.isfile(contract_path):
            contract = _read_json(contract_path, require_object=True)
            ending = contract.get("ending")
            if ending:
                consistency.extend(["--style", ending])
        if warn_only_consistency:
            consistency.append("--warn-only")
        if allow_script:
            consistency.append("--allow-script")
        rc = vc.main(consistency)
        if rc:
            return fail(rc, "원문 보존 또는 일관성 검사 실패")
        with open(candidate, encoding="utf-8") as handle:
            after_text = handle.read()
        with open(source_path, encoding="utf-8") as handle:
            before_text = handle.read()
        integrity_report = integrity.scan_text(
            after_text,
            baseline=before_text,
            structure=contract.get("structure") if contract else None,
        )
        integrity.write_report(os.path.join(outdir, "integrity.json"), integrity_report)
        print(integrity.render_report(integrity_report))
        if integrity_report["fail"]:
            return fail(1, "문서 완전성 검사 실패")
        ending_report = _candidate_ending_report(candidate, contract) if contract else None
        if ending_report and ending_report["explicit"] and ending_report["mismatched"]:
            print(
                "오류: 명시한 목적의 종결과 다른 문장이 남았습니다 — "
                f"목표 {ending_report['target']} · 실제 우세 "
                f"{ending_report['observed_dominant']} · 불일치 {ending_report['mismatched']}건",
                file=sys.stderr,
            )
            return fail(1, "명시 목적 종결 불일치")
        rc = run_gate(candidate, source_path=source_path)
        if rc:
            return fail(rc, "문체 게이트 실패")
        _reject_symlink(final)
        os.replace(candidate, final)
        purpose_report = None
        if contract:
            purpose_report = purpose_check.check_dir(outdir)
            if ending_report:
                purpose_report["target_ending"] = ending_report["target"]
                purpose_report["observed_dominant"] = ending_report["observed_dominant"]
                purpose_report["dominant"] = ending_report["observed_dominant"]
                purpose_report["ending_counts"] = ending_report["counts"]
            print(
                f"목적 {purpose_report.get('purpose')} · 목표 종결 "
                f"{purpose_report.get('target_ending') or purpose_report.get('ending')} · "
                f"실제 우세 {purpose_report.get('observed_dominant')}"
            )
            for warning in purpose_report.get("warnings") or []:
                print(f"  경고: {warning}")
        summary = rem.write_summary(outdir)
        print(
            f"변경 {summary['changed']}건 · 유지 {summary['unchanged']}건 · "
            f"{os.path.join(outdir, 'summary.md')}"
        )
        write_pipeline(
            outdir,
            remove_fields=("error", "failure_artifacts"),
            stage="finish",
            exit_code=0,
            final=os.path.basename(final),
            purpose=purpose_report,
            summary={
                "changed": summary["changed"],
                "unchanged": summary["unchanged"],
                "prose": summary["prose"],
                "change_ratio": summary["change_ratio"],
                "changed_units": summary["changed_units"],
                "compared_units": summary["compared_units"],
            },
        )
        return 0
    except (OSError, ValueError, json.JSONDecodeError, UnicodeError) as exc:
        print(f"오류: finish 상태를 처리할 수 없습니다 — {exc}", file=sys.stderr)
        try:
            return fail(2, str(exc))
        except (OSError, ValueError, json.JSONDecodeError):
            return 2
    finally:
        if os.path.lexists(candidate):
            try:
                _reject_symlink(candidate)
                os.unlink(candidate)
            except (OSError, ValueError):
                pass


def import_edits(
    outdir: str,
    edits_path: str,
    *,
    overwrite: bool = False,
    allow_script: bool = False,
) -> int:
    try:
        result = rem.apply_edits(
            outdir,
            edits_path,
            overwrite=overwrite,
            allow_script=allow_script,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        write_pipeline(outdir, stage="failed", exit_code=2, error=str(exc))
        return 2
    progress_path = os.path.join(outdir, "progress.json")
    if os.path.isfile(progress_path):
        with open(progress_path, encoding="utf-8") as handle:
            progress = json.load(handle)
        progress["remaining_unreviewed"] = result["remaining_unreviewed"]
        write_json(progress_path, progress)
    print(
        f"반영 {result['applied']} · 건너뜀 {result['skipped']} · "
        f"미검토 {result['remaining_unreviewed']}"
    )
    for err in result["errors"]:
        print(f"  오류: {err}", file=sys.stderr)
    write_pipeline(
        outdir,
        stage="failed" if result["errors"] else "import",
        exit_code=2 if result["errors"] else 0,
        error=("; ".join(result["errors"]) if result["errors"] else None),
        last_import={
            "applied": result["applied"],
            "skipped": result["skipped"],
            "errors": result["errors"],
            "remaining_unreviewed": result["remaining_unreviewed"],
        },
    )
    return 2 if result["errors"] else 0


def suggest_voice(outdir: str, input_path: str | None, *, purpose_id: str | None = None) -> int:
    text = ""
    name = ""
    purpose = purpose_id
    if input_path and os.path.isfile(input_path):
        with open(input_path, encoding="utf-8") as handle:
            text = handle.read()
        name = os.path.basename(input_path)
    else:
        fallback = os.path.join(outdir, "01_input.txt")
        if os.path.isfile(fallback):
            with open(fallback, encoding="utf-8") as handle:
                text = handle.read()
            name = "01_input.txt"
    contract_path = os.path.join(outdir, "contract.json")
    if os.path.isfile(contract_path):
        with open(contract_path, encoding="utf-8") as handle:
            contract = json.load(handle)
        purpose = purpose or contract.get("purpose")
    if not text:
        print("오류: 어투 제안은 입력 파일 또는 01_input.txt 가 필요합니다.", file=sys.stderr)
        return 2
    report = voice_mod.guess_voice(text, purpose=purpose, name=name)
    write_json(os.path.join(outdir, "voice_suggest.json"), {
        "id": report["id"],
        "label": report["label"],
        "score": report["score"],
        "reason": report["reason"],
        "alternatives": report["alternatives"],
        "ranked": report["ranked"],
    })
    print(voice_mod.format_guess(report, applied=False))
    return 0


def suggest_modules(outdir: str, input_path: str | None, *, purpose_id: str | None = None) -> int:
    text = ""
    name = ""
    purpose = purpose_id
    if input_path and os.path.isfile(input_path):
        with open(input_path, encoding="utf-8") as handle:
            text = handle.read()
        name = os.path.basename(input_path)
    else:
        fallback = os.path.join(outdir, "01_input.txt")
        if os.path.isfile(fallback):
            with open(fallback, encoding="utf-8") as handle:
                text = handle.read()
            name = "01_input.txt"
    contract_path = os.path.join(outdir, "contract.json")
    if os.path.isfile(contract_path):
        with open(contract_path, encoding="utf-8") as handle:
            contract = json.load(handle)
        purpose = purpose or contract.get("purpose")
    if not text:
        print("오류: 제안은 입력 파일 또는 01_input.txt 가 필요합니다.", file=sys.stderr)
        return 2
    reports = {
        "voice": voice_mod.guess_voice(text, purpose=purpose, name=name),
    }
    print(voice_mod.format_guess(reports["voice"], applied=False))
    for layer_id in ("grammar", "expression", "format"):
        report = mods.guess_layer(layer_id, text, purpose=purpose, name=name)
        reports[layer_id] = {
            "id": report["id"],
            "label": report["label"],
            "score": report["score"],
            "reason": report["reason"],
            "alternatives": report["alternatives"],
        }
        print(mods.format_guess(layer_id, reports[layer_id], applied=False))
    write_json(os.path.join(outdir, "module_suggest.json"), reports)
    write_json(os.path.join(outdir, "voice_suggest.json"), {
        "id": reports["voice"]["id"],
        "label": reports["voice"]["label"],
        "score": reports["voice"]["score"],
        "reason": reports["voice"]["reason"],
        "alternatives": reports["voice"]["alternatives"],
    })
    return 0


def export_remaining(outdir: str, *, emit_prompt: bool = False) -> int:
    if not os.path.isfile(os.path.join(outdir, "worksheet.md")):
        print("오류: worksheet.md 없음 — 먼저 prepare를 실행하세요.", file=sys.stderr)
        return 2
    payload = rem.export_remaining(outdir)
    print(f"remaining {payload['count']} → {os.path.join(outdir, 'remaining.json')}")
    if payload.get("batches"):
        print(f"  배치 {len(payload['batches'])}개")
    if emit_prompt:
        prompt_path = rem.write_edit_prompt(outdir, payload)
        print(f"  프롬프트 {prompt_path}")
    write_pipeline(
        outdir,
        remaining=payload["count"],
        remaining_batches=len(payload.get("batches") or []),
    )
    return 0


def write_run_summary(outdir: str) -> int:
    if not os.path.isfile(os.path.join(outdir, "worksheet.md")):
        print("오류: worksheet.md 없음", file=sys.stderr)
        return 2
    if not os.path.isfile(os.path.join(outdir, "segments.json")):
        print("오류: segments.json 없음", file=sys.stderr)
        return 2
    summary = rem.write_summary(outdir)
    print(
        f"변경 {summary['changed']}건 → {os.path.join(outdir, 'summary.md')}"
    )
    write_pipeline(
        outdir,
        summary={
            "changed": summary["changed"],
            "unchanged": summary["unchanged"],
            "prose": summary["prose"],
            "change_ratio": summary["change_ratio"],
            "changed_units": summary["changed_units"],
            "compared_units": summary["compared_units"],
        },
    )
    return 0


def status(outdir: str) -> int:
    if not os.path.isdir(outdir):
        print(f"오류: run 디렉터리 없음 — {outdir}", file=sys.stderr)
        return 2
    names = (
        "01_input.txt",
        "contract.json",
        "segments.json",
        "worksheet.md",
        "progress.json",
        "remaining.json",
        "remaining-prompt.md",
        "integrity.json",
        "voice_suggest.json",
        "module_suggest.json",
        "outline.md",
        "draft.md",
        "slots.json",
        "pipeline.json",
        "final.md",
        "changes.json",
        "summary.md",
        "script_audit.json",
    )
    print(f"run: {outdir}")
    for name in names:
        path = os.path.join(outdir, name)
        print(f"  {'ok' if os.path.isfile(path) else '--'} {name}")
    pipeline_path = os.path.join(outdir, "pipeline.json")
    if os.path.isfile(pipeline_path):
        pipeline = _read_json(pipeline_path, require_object=True)
        state = [f"단계 {pipeline.get('stage') or '없음'}"]
        if pipeline.get("exit_code") is not None:
            state.append(f"종료 {pipeline['exit_code']}")
        if pipeline.get("generation"):
            state.append(f"세대 {pipeline['generation']}")
        print("  " + " · ".join(state))
        if pipeline.get("error"):
            print(f"  최근 오류 {pipeline['error']}")
        if pipeline.get("previous_finish"):
            print(f"  이전 finish {pipeline['previous_finish']}")
        if pipeline.get("failure_artifacts"):
            print(f"  실패 산출물 {pipeline['failure_artifacts']}")
    progress_path = os.path.join(outdir, "progress.json")
    if os.path.isfile(progress_path):
        with open(progress_path, encoding="utf-8") as handle:
            progress = json.load(handle)
        print(
            f"  미검토 {progress.get('remaining_unreviewed')} / "
            f"문장 {progress.get('prose')} · 자동 {progress.get('auto_fixed')}"
        )
    remaining_path = os.path.join(outdir, "remaining.json")
    if os.path.isfile(remaining_path):
        with open(remaining_path, encoding="utf-8") as handle:
            remaining = json.load(handle)
        print(f"  remaining.json 미검토 {remaining.get('count')}")
    summary_path = os.path.join(outdir, "changes.json")
    if os.path.isfile(summary_path):
        with open(summary_path, encoding="utf-8") as handle:
            summary = json.load(handle)
        print(f"  변경 {summary.get('changed')} · 유지 {summary.get('unchanged')}")
    contract_path = os.path.join(outdir, "contract.json")
    if os.path.isfile(contract_path):
        with open(contract_path, encoding="utf-8") as handle:
            contract = json.load(handle)
        print(f"  목적 {contract.get('purpose')} · 종결 {contract.get('ending')}")
        if contract.get("voice"):
            print(
                f"  어투 {contract.get('voice')} · {contract.get('voice_label')} · "
                f"{' · '.join(contract.get('voice_traits') or [])}"
            )
        extras = []
        for layer_id in ("grammar", "expression", "format"):
            if contract.get(layer_id):
                extras.append(f"{contract[layer_id]} ({contract.get(f'{layer_id}_label')})")
        if extras:
            print("  레이어 " + " · ".join(extras))
    return 0


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="한국어 윤문 파이프라인")
    ap.add_argument("input", nargs="?", help="입력 텍스트")
    ap.add_argument("--outdir", default=None)
    ap.add_argument(
        "--mode",
        choices=(
            "prepare",
            "deterministic",
            "finish",
            "status",
            "remaining",
            "import",
            "summary",
            "voice",
            "suggest",
            "draft",
            "stamp-clean",
            "import-slots",
        ),
        default="prepare",
    )
    ap.add_argument("--new-run", action="store_true", help="날짜 런 디렉터리를 만들고 입력을 복사")
    ap.add_argument("--runs-root", default=None)
    ap.add_argument(
        "--purpose",
        default=None,
        help="editorial|column|explainer|paper|report|report-bok|email|digest|auto",
    )
    ap.add_argument(
        "--voice",
        default=None,
        help="추상 어투 id 또는 auto. 목록: load_voice.py --list",
    )
    ap.add_argument(
        "--grammar",
        default=None,
        help="맞춤법 레이어: auto|standard|strict|light",
    )
    ap.add_argument(
        "--expression",
        default=None,
        help="표현 레이어: auto|preserve|tighten|humanize",
    )
    ap.add_argument(
        "--format",
        default=None,
        help="형식 레이어: auto|email-brief|report-memo|…",
    )
    ap.add_argument("--edits", default=None, help="import 모드의 JSON/JSONL 경로")
    ap.add_argument("--overwrite", action="store_true", help="이미 채운 칸도 덮어씀")
    ap.add_argument(
        "--allow-script",
        action="store_true",
        help="확인한 이질 글자를 import/finish에서 명시적으로 허용",
    )
    ap.add_argument(
        "--emit-prompt",
        action="store_true",
        help="prepare/remaining 모드에서 에이전트 수정안 작성 안내를 파일로 남김",
    )
    return ap


def _resolve_outdir(args) -> str:
    if args.new_run:
        if args.mode not in {"prepare", "deterministic", "draft"}:
            raise ValueError(
                "--new-run은 prepare, deterministic, draft 모드에서만 사용할 수 있습니다"
            )
        if not args.input:
            raise ValueError("--new-run은 입력 파일이 필요합니다")
        if not os.path.isfile(args.input):
            raise ValueError(f"입력 파일을 찾을 수 없습니다: {args.input}")
        if args.outdir:
            outdir = os.path.abspath(args.outdir)
            if os.path.lexists(outdir):
                _validate_run_paths(outdir)
                if os.listdir(outdir):
                    raise ValueError(
                        f"--new-run --outdir 대상은 비어 있어야 합니다: {outdir}"
                    )
            else:
                _ensure_directory(outdir, create=True)
        else:
            outdir = next_run_dir(args.runs_root)
        print(f"run_dir → {outdir}")
        return outdir
    if not args.outdir:
        raise ValueError("--outdir 가 필요합니다 (또는 --new-run)")
    outdir = os.path.abspath(args.outdir)
    may_create = args.mode in {"prepare", "deterministic"} or (
        args.mode == "draft" and bool(args.input)
    )
    return _validate_run_paths(outdir, create=may_create and not os.path.lexists(outdir))


def _execute(args, outdir: str) -> int:
    if args.new_run:
        source_path, digest = _snapshot_source(args.input, outdir)
        args.input = source_path
        write_pipeline(
            outdir,
            stage="new-run",
            input="01_input.txt",
            source_sha256=digest,
        )

    if args.mode == "remaining":
        return export_remaining(outdir, emit_prompt=args.emit_prompt)

    if args.mode == "stamp-clean":
        _begin_mutation(outdir, "stamp-cleaning")
        result = rem.stamp_clean(outdir)
        progress_path = os.path.join(outdir, "progress.json")
        if os.path.isfile(progress_path):
            progress = _read_json(progress_path, require_object=True)
            progress["remaining_unreviewed"] = result["remaining_unreviewed"]
            write_json(progress_path, progress)
        print(
            f"유지 스탬프 {result['applied']} · 손볼 칸 {result.get('needs_edit', 0)} · "
            f"미검토 {result['remaining_unreviewed']}"
        )
        stamp_state = {
            "applied": result["applied"],
            "needs_edit": result.get("needs_edit", 0),
            "remaining_unreviewed": result["remaining_unreviewed"],
            "errors": result["errors"],
        }
        write_pipeline(
            outdir,
            stage="failed" if result["errors"] else "stamp-clean",
            exit_code=2 if result["errors"] else 0,
            error=("; ".join(result["errors"]) if result["errors"] else None),
            last_stamp=stamp_state,
        )
        return 2 if result["errors"] else 0

    if args.mode == "import-slots":
        if args.edits and not os.path.isfile(args.edits):
            raise ValueError(f"slots JSON을 찾을 수 없습니다: {args.edits}")
        _begin_mutation(outdir, "importing-slots")
        result = _draft_apply_slots_atomic(outdir, args.edits)
        print(f"슬롯 반영 {result['filled']}/{result['slots']}")
        write_pipeline(outdir, stage="import-slots", draft="draft.md")
        return 0

    if args.mode == "voice":
        return suggest_voice(outdir, args.input, purpose_id=args.purpose)

    if args.mode == "suggest":
        return suggest_modules(outdir, args.input, purpose_id=args.purpose)

    if args.mode == "draft":
        if args.input and not args.new_run:
            if not os.path.isfile(args.input):
                raise ValueError(f"입력 파일을 찾을 수 없습니다: {args.input}")
        _begin_mutation(outdir, "drafting")
        if args.input and not args.new_run:
            source_path, digest = _snapshot_source(args.input, outdir)
            args.input = source_path
            write_pipeline(
                outdir,
                stage="source-snapshot",
                input="01_input.txt",
                source_sha256=digest,
            )
        if args.input and (
            args.purpose
            or args.format
            or not os.path.isfile(os.path.join(outdir, "contract.json"))
        ):
            save_contract(
                args.input,
                outdir,
                args.purpose or "auto",
                voice=args.voice,
                grammar=args.grammar,
                expression=args.expression,
                format_id=args.format,
            )
        selected_format = (
            args.format if args.format and args.format not in {"auto", "none"} else None
        )
        payload = _draft_build_atomic(outdir, selected_format)
        print(
            f"초안 {payload['format']} ({payload['label']}) · "
            f"칸 {len(payload['slots'])} · {os.path.join(outdir, 'outline.md')}"
        )
        write_pipeline(outdir, stage="draft", draft="draft.md")
        return 0

    if args.mode == "summary":
        return write_run_summary(outdir)

    if args.mode == "import":
        if not args.edits:
            raise ValueError("import는 --edits 가 필요합니다")
        if not os.path.isfile(args.edits):
            raise ValueError(f"edits 파일을 찾을 수 없습니다: {args.edits}")
        _begin_mutation(outdir, "importing")
        return import_edits(
            outdir,
            args.edits,
            overwrite=args.overwrite,
            allow_script=args.allow_script,
        )

    if args.mode == "finish":
        return finish(outdir, allow_script=args.allow_script)

    if not args.input:
        raise ValueError("prepare/deterministic 모드는 입력 파일이 필요합니다")
    if not os.path.isfile(args.input):
        raise ValueError(f"입력 파일을 찾을 수 없습니다: {args.input}")
    _begin_mutation(outdir, "preparing")
    source_path, digest = _snapshot_source(args.input, outdir)
    write_pipeline(
        outdir,
        stage="source-snapshot",
        input="01_input.txt",
        source_sha256=digest,
    )
    if args.purpose or args.voice or args.grammar or args.expression or args.format:
        save_contract(
            source_path,
            outdir,
            args.purpose or "auto",
            voice=args.voice,
            grammar=args.grammar,
            expression=args.expression,
            format_id=args.format,
        )
    rc = prepare(
        source_path,
        outdir,
        mark_rest_unchanged=(args.mode == "deterministic"),
        emit_prompt=(args.emit_prompt and args.mode == "prepare"),
    )
    if rc:
        return rc
    if args.mode == "prepare":
        return 0
    return finish(outdir, allow_script=args.allow_script)


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    try:
        outdir = _resolve_outdir(args)
        if args.mode == "status":
            _validate_state_json(outdir)
            return status(outdir)
        with RunLock(outdir):
            _validate_run_paths(outdir)
            _validate_state_json(outdir)
            try:
                exit_code = _execute(args, outdir)
            except (OSError, ValueError, json.JSONDecodeError, UnicodeError) as exc:
                _record_active_failure(outdir, 2, str(exc))
                raise
            if exit_code:
                _record_active_failure(
                    outdir,
                    exit_code,
                    f"단계가 종료 코드 {exit_code}로 실패",
                )
            return exit_code
    except (OSError, ValueError, json.JSONDecodeError, UnicodeError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
