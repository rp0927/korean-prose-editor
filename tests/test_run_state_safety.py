#!/usr/bin/env python3
"""Run provenance, locking, atomic retry, and strict edit-contract tests."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
RUNNER = os.path.join(SCRIPTS, "run_copyedit.py")
sys.path.insert(0, SCRIPTS)

import remaining as rem  # noqa: E402
import run_copyedit as runner  # noqa: E402


def _write(directory: str, name: str, text: str) -> str:
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return path


def _prepare(tmp: str, text: str = "문장은 계속 이어진다.\n") -> tuple[str, str]:
    source = _write(tmp, "source.txt", text)
    outdir = os.path.join(tmp, "run")
    rc = runner.main([source, "--outdir", outdir, "--mode", "prepare", "--purpose", "column"])
    if rc:
        raise AssertionError(f"prepare failed: {rc}")
    return source, outdir


class TestSourceSnapshot(unittest.TestCase):
    def test_prepare_copies_source_and_records_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = "첫 문장이다.\r\n둘째 문장이다.\r\n"
            source, outdir = _prepare(tmp, original)
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("나중에 바뀐 외부 파일이다.\n")
            snapshot = os.path.join(outdir, "01_input.txt")
            with open(snapshot, "rb") as handle:
                saved = handle.read()
            self.assertEqual(saved, original.encode("utf-8"))
            with open(os.path.join(outdir, "pipeline.json"), encoding="utf-8") as handle:
                pipeline = json.load(handle)
            self.assertEqual(pipeline["input"], "01_input.txt")
            self.assertEqual(pipeline["source_sha256"], hashlib.sha256(saved).hexdigest())

    def test_finish_rejects_segment_snapshot_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            _source, outdir = _prepare(tmp)
            segments_path = os.path.join(outdir, "segments.json")
            with open(segments_path, encoding="utf-8") as handle:
                payload = json.load(handle)
            payload["segments"][0]["core"] = "다른 문장이다."
            with open(segments_path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
            rc = runner.main(["--outdir", outdir, "--mode", "finish"])
            self.assertEqual(rc, 2)
            self.assertFalse(os.path.exists(os.path.join(outdir, "final.md")))
            with open(os.path.join(outdir, "pipeline.json"), encoding="utf-8") as handle:
                state = json.load(handle)
            self.assertEqual(state["stage"], "failed")
            self.assertEqual(state["exit_code"], 2)


class TestFinishState(unittest.TestCase):
    def test_failed_retry_hides_previous_success_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", "계획이 됬다.\n")
            outdir = os.path.join(tmp, "run")
            self.assertEqual(
                runner.main([
                    source, "--outdir", outdir, "--mode", "deterministic",
                    "--purpose", "column",
                ]),
                0,
            )
            self.assertTrue(os.path.isfile(os.path.join(outdir, "final.md")))
            worksheet = os.path.join(outdir, "worksheet.md")
            with open(worksheet, encoding="utf-8") as handle:
                content = handle.read()
            content = content.replace("윤문: 계획이 됐다.", "윤문: 2026년 계획이다.")
            with open(worksheet, "w", encoding="utf-8") as handle:
                handle.write(content)
            rc = runner.main(["--outdir", outdir, "--mode", "finish"])
            self.assertNotEqual(rc, 0)
            for name in runner.FINISH_ARTIFACTS:
                self.assertFalse(os.path.lexists(os.path.join(outdir, name)), name)
            self.assertTrue(os.path.isdir(os.path.join(outdir, ".previous-finish")))
            with open(os.path.join(outdir, "pipeline.json"), encoding="utf-8") as handle:
                state = json.load(handle)
            self.assertEqual(state["stage"], "failed")
            self.assertEqual(state["exit_code"], rc)
            previous = os.path.join(outdir, state["previous_finish"])
            self.assertTrue(os.path.isfile(os.path.join(previous, "final.md")))
            self.assertIsNone(state["failure_artifacts"])

    def test_postprocessing_failure_removes_promoted_final(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", "문장은 계속 이어진다.\n")
            outdir = os.path.join(tmp, "run")
            self.assertEqual(
                runner.main([
                    source, "--outdir", outdir, "--mode", "deterministic",
                    "--purpose", "column",
                ]),
                0,
            )
            with mock.patch.object(runner.rem, "write_summary", side_effect=OSError("summary denied")):
                rc = runner.main(["--outdir", outdir, "--mode", "finish"])
            self.assertEqual(rc, 2)
            self.assertFalse(os.path.exists(os.path.join(outdir, "final.md")))
            with open(os.path.join(outdir, "pipeline.json"), encoding="utf-8") as handle:
                state = json.load(handle)
            self.assertEqual(state["stage"], "failed")
            previous = os.path.join(outdir, state["previous_finish"])
            failed = os.path.join(outdir, state["failure_artifacts"])
            self.assertNotEqual(previous, failed)
            self.assertTrue(os.path.isfile(os.path.join(previous, "final.md")))
            self.assertTrue(os.path.isfile(os.path.join(failed, "script_audit.json")))

    def test_new_mutation_invalidates_visible_finish_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", "문장은 계속 이어진다.\n")
            outdir = os.path.join(tmp, "run")
            self.assertEqual(
                runner.main([
                    source, "--outdir", outdir, "--mode", "deterministic",
                    "--purpose", "column",
                ]),
                0,
            )
            edits = _write(tmp, "bad.json", json.dumps([{"idx": 999, "rule": "변경없음"}]))
            self.assertEqual(
                runner.main(["--outdir", outdir, "--mode", "import", "--edits", edits]),
                2,
            )
            for name in runner.FINISH_ARTIFACTS:
                self.assertFalse(os.path.lexists(os.path.join(outdir, name)), name)


class TestPathAndLockSafety(unittest.TestCase):
    def test_new_run_explicit_outdir_must_be_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", "문장이다.\n")
            outdir = os.path.join(tmp, "run")
            os.mkdir(outdir)
            marker = _write(outdir, "keep.txt", "keep")
            result = subprocess.run(
                [sys.executable, RUNNER, source, "--new-run", "--outdir", outdir],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertNotIn("Traceback", result.stderr)
            with open(marker, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "keep")

    def test_output_symlink_is_rejected_without_touching_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", "문장이다.\n")
            outside = _write(tmp, "outside.txt", "outside")
            outdir = os.path.join(tmp, "run")
            os.mkdir(outdir)
            os.symlink(outside, os.path.join(outdir, "worksheet.md"))
            rc = runner.main([source, "--outdir", outdir, "--mode", "prepare"])
            self.assertEqual(rc, 2)
            with open(outside, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "outside")

    def test_existing_lock_is_controlled_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            _source, outdir = _prepare(tmp)
            with open(os.path.join(outdir, ".run.lock"), "w", encoding="utf-8") as handle:
                json.dump({"pid": 999999, "token": "held"}, handle)
            result = subprocess.run(
                [sys.executable, RUNNER, "--outdir", outdir, "--mode", "remaining"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("자동으로 지우지 않습니다", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_missing_outdir_and_malformed_status_are_controlled(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = subprocess.run(
                [sys.executable, RUNNER, "--outdir", os.path.join(tmp, "none"), "--mode", "stamp-clean"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(missing.returncode, 2)
            self.assertNotIn("Traceback", missing.stderr)
            outdir = os.path.join(tmp, "run")
            os.mkdir(outdir)
            _write(outdir, "pipeline.json", "{")
            malformed = subprocess.run(
                [sys.executable, RUNNER, "--outdir", outdir, "--mode", "status"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(malformed.returncode, 2)
            self.assertNotIn("Traceback", malformed.stderr)

    def test_missing_input_with_purpose_is_controlled(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [
                    sys.executable,
                    RUNNER,
                    os.path.join(tmp, "missing.txt"),
                    "--outdir",
                    os.path.join(tmp, "run"),
                    "--mode",
                    "prepare",
                    "--purpose",
                    "column",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertNotIn("Traceback", result.stderr)

    def test_prepare_subprocess_failure_is_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", "문장이다.\n")
            outdir = os.path.join(tmp, "run")
            with mock.patch.object(runner.seg, "main", return_value=2):
                rc = runner.main([source, "--outdir", outdir, "--mode", "prepare"])
            self.assertEqual(rc, 2)
            with open(os.path.join(outdir, "pipeline.json"), encoding="utf-8") as handle:
                state = json.load(handle)
            self.assertEqual(state["stage"], "failed")
            self.assertEqual(state["exit_code"], 2)
            self.assertIn("종료 코드 2", state["error"])

    def test_mode_new_run_is_not_a_mode_choice(self):
        result = subprocess.run(
            [sys.executable, RUNNER, "--mode", "new-run"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid choice", result.stderr)


class TestStrictEdits(unittest.TestCase):
    def test_schema_error_and_semantic_error_never_partially_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            _source, outdir = _prepare(tmp, "첫 문장이다.\n둘째 문장이다.\n")
            worksheet = os.path.join(outdir, "worksheet.md")
            with open(worksheet, encoding="utf-8") as handle:
                before = handle.read()
            invalid_payloads = [
                [{"idx": 1, "rule": "변경없음"}, {"idx": 999, "rule": "변경없음"}],
                [{"idx": True, "rule": "변경없음"}],
                [{"idx": 1.0, "rule": "변경없음"}],
                [{"idx": 1, "rule": "변경없음"}, {"idx": 1, "rule": "중복"}],
                [{"idx": 1, "id": "1", "rule": "변경없음"}],
                [{"idx": 1, "yun": [], "rule": "변경없음"}],
            ]
            for number, payload in enumerate(invalid_payloads):
                edits = _write(tmp, f"invalid-{number}.json", json.dumps(payload))
                try:
                    result = rem.apply_edits(outdir, edits)
                    self.assertTrue(result["errors"])
                    self.assertEqual(result["applied"], 0)
                except ValueError:
                    pass
                with open(worksheet, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), before)

    def test_all_field_separators_are_rejected_atomically(self):
        separators = "\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029"
        with tempfile.TemporaryDirectory() as tmp:
            _source, outdir = _prepare(tmp)
            worksheet = os.path.join(outdir, "worksheet.md")
            with open(worksheet, encoding="utf-8") as handle:
                before = handle.read()
            for position, separator in enumerate(separators):
                for field in ("yun", "rule", "purpose"):
                    payload = {"idx": 1, "yun": "문장은 계속 이어진다.", "rule": "표현"}
                    payload[field] = "앞" + separator + "뒤"
                    edits = _write(
                        tmp,
                        f"separator-{position}-{field}.json",
                        json.dumps([payload], ensure_ascii=False),
                    )
                    result = rem.apply_edits(outdir, edits)
                    self.assertEqual(result["applied"], 0, (position, field))
                    self.assertTrue(result["errors"], (position, field))
                    with open(worksheet, encoding="utf-8") as handle:
                        self.assertEqual(handle.read(), before)

    def test_hidden_controls_are_rejected_atomically(self):
        controls = ("\x00", "\x07", "\u200b", "\u202e", "\u2066")
        with tempfile.TemporaryDirectory() as tmp:
            _source, outdir = _prepare(tmp)
            worksheet = os.path.join(outdir, "worksheet.md")
            with open(worksheet, encoding="utf-8") as handle:
                before = handle.read()
            for position, control in enumerate(controls):
                edits = _write(
                    tmp,
                    f"control-{position}.json",
                    json.dumps(
                        [{"idx": 1, "yun": f"문장은{control} 계속 이어진다.", "rule": "표현"}],
                        ensure_ascii=False,
                    ),
                )
                result = rem.apply_edits(outdir, edits)
                self.assertEqual(result["applied"], 0)
                self.assertTrue(result["errors"])
                with open(worksheet, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), before)

    def test_allow_script_is_applied_on_import_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            _source, outdir = _prepare(tmp, "actin을 측정한다.\n")
            edits = _write(
                tmp,
                "greek.json",
                json.dumps(
                    [{"idx": 1, "yun": "αactin을 측정한다.", "rule": "확인"}],
                    ensure_ascii=False,
                ),
            )
            self.assertEqual(
                runner.main(["--outdir", outdir, "--mode", "import", "--edits", edits]),
                2,
            )
            self.assertEqual(
                runner.main([
                    "--outdir", outdir, "--mode", "import", "--edits", edits,
                    "--allow-script",
                ]),
                0,
            )
            self.assertEqual(
                runner.main(["--outdir", outdir, "--mode", "finish"]),
                5,
            )
            self.assertEqual(
                runner.main([
                    "--outdir", outdir, "--mode", "finish", "--allow-script",
                ]),
                0,
            )

    def test_stamp_clean_updates_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", "하늘이 맑다.\n")
            outdir = os.path.join(tmp, "run")
            self.assertEqual(
                runner.main([
                    source, "--outdir", outdir, "--mode", "prepare",
                    "--purpose", "column", "--expression", "preserve",
                ]),
                0,
            )
            self.assertEqual(runner.main(["--outdir", outdir, "--mode", "stamp-clean"]), 0)
            with open(os.path.join(outdir, "progress.json"), encoding="utf-8") as handle:
                progress = json.load(handle)
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                remaining = json.load(handle)
            self.assertEqual(progress["remaining_unreviewed"], remaining["count"])
            self.assertEqual(remaining["count"], 0)


class TestContractReporting(unittest.TestCase):
    def test_explicit_purpose_ending_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", "문장은 계속 이어져요.\n")
            outdir = os.path.join(tmp, "run")
            rc = runner.main([
                source, "--outdir", outdir, "--mode", "deterministic", "--purpose", "column",
            ])
            self.assertEqual(rc, 1)
            self.assertFalse(os.path.exists(os.path.join(outdir, "final.md")))

    def test_explicit_layer_prints_applied_and_separate_suggestion(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", "이 기능에 있어서 검토가 필요하다.\n")
            outdir = os.path.join(tmp, "run")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                rc = runner.main([
                    source, "--outdir", outdir, "--mode", "prepare", "--purpose", "column",
                    "--grammar", "standard",
                ])
            self.assertEqual(rc, 0)
            rendered = output.getvalue()
            self.assertIn("맞춤법 적용: standard", rendered)
            self.assertIn("맞춤법 제안:", rendered)

    def test_quote_only_ending_is_excluded_from_explicit_target_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(
                tmp, "source.txt", '“오늘은 맑아요.” 그는 말했다. 일정은 유지한다.\n'
            )
            outdir = os.path.join(tmp, "run")
            rc = runner.main([
                source, "--outdir", outdir, "--mode", "deterministic",
                "--purpose", "column",
            ])
            self.assertEqual(rc, 0)

    def test_existing_hard_style_in_source_is_baseline_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = _write(tmp, "source.txt", '# 문구를 박는다\n\n본문은 유지한다.\n')
            outdir = os.path.join(tmp, "run")
            rc = runner.main([
                source, "--outdir", outdir, "--mode", "deterministic",
                "--purpose", "column",
            ])
            self.assertEqual(rc, 0)

    def test_multiline_prose_is_kept_byte_exact_in_deterministic_mode(self):
        cases = (
            "계획이 됬고  \n결과를 공유한다. 다음이다. 마지막이다.\n",
            "계획이 됬고\\\n결과를 공유한다. 다음이다. 마지막이다.\n",
        )
        for source_text in cases:
            with self.subTest(source=source_text), tempfile.TemporaryDirectory() as tmp:
                source = _write(tmp, "source.txt", source_text)
                outdir = os.path.join(tmp, "run")
                rc = runner.main([
                    source, "--outdir", outdir, "--mode", "deterministic",
                    "--purpose", "column",
                ])
                self.assertEqual(rc, 0)
                with open(os.path.join(outdir, "final.md"), encoding="utf-8", newline="") as handle:
                    self.assertEqual(handle.read(), source_text)

    def test_multiline_prose_manual_rewrite_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            _source, outdir = _prepare(
                tmp,
                "첫 줄이다  \n둘째 줄이다. 다음이다. 마지막이다.\n",
            )
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                idx = json.load(handle)["items"][0]["idx"]
            edits = _write(
                tmp,
                "edits.json",
                json.dumps([{"idx": idx, "yun": "한 줄로 바꾼다.", "rule": "표현"}], ensure_ascii=False),
            )
            result = rem.apply_edits(outdir, edits)
            self.assertEqual(result["applied"], 0)
            self.assertTrue(any("줄바꿈" in error for error in result["errors"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
