#!/usr/bin/env python3
"""In-process runner: new-run, status, combined prepare."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
RUNNER = os.path.join(SCRIPTS, "run_copyedit.py")


def _write(directory: str, name: str, text: str) -> str:
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


class TestNewRun(unittest.TestCase):
    def test_missing_input_is_a_controlled_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [
                    sys.executable, RUNNER, "붙여넣은 텍스트",
                    "--new-run", "--mode", "prepare",
                    "--runs-root", os.path.join(tmp, "runs"),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("입력 파일을 찾을 수 없습니다", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_default_run_root_is_inside_skill_and_overridable(self):
        probe = subprocess.run(
            [sys.executable, "-c", (
                "import os,sys; sys.path.insert(0, sys.argv[1]); "
                "import run_copyedit as r; print(r.runs_root())"
            ), SCRIPTS],
            capture_output=True,
            text=True,
        )
        self.assertEqual(probe.returncode, 0, probe.stderr)
        self.assertEqual(probe.stdout.strip(), os.path.join(ROOT, "_workspace"))

    def test_allocates_and_prepares(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = _write(tmp, "in.txt", "그 계획이 됬어요.\n내일은 비가 온다.\n")
            runs = os.path.join(tmp, "runs")
            result = subprocess.run(
                [
                    sys.executable, RUNNER, inp,
                    "--new-run", "--mode", "prepare",
                    "--runs-root", runs,
                    "--purpose", "column",
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("run_dir →", result.stdout)
            run_dir = [ln.split("→", 1)[1].strip() for ln in result.stdout.splitlines() if "run_dir →" in ln][0]
            self.assertTrue(os.path.isfile(os.path.join(run_dir, "01_input.txt")))
            self.assertTrue(os.path.isfile(os.path.join(run_dir, "worksheet.md")))
            self.assertTrue(os.path.isfile(os.path.join(run_dir, "progress.json")))
            self.assertTrue(os.path.isfile(os.path.join(run_dir, "pipeline.json")))
            self.assertTrue(os.path.isfile(os.path.join(run_dir, "remaining.json")))
            with open(os.path.join(run_dir, "remaining.json"), encoding="utf-8") as handle:
                remaining = json.load(handle)
            self.assertGreater(remaining["count"], 0)
            self.assertEqual(remaining["purpose"], "column")
            with open(os.path.join(run_dir, "contract.json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["purpose"], "column")
            with open(os.path.join(run_dir, "progress.json"), encoding="utf-8") as handle:
                progress = json.load(handle)
            self.assertGreaterEqual(progress["auto_fixed"], 1)
            self.assertGreater(progress["remaining_unreviewed"], 0)
            with open(os.path.join(run_dir, "pipeline.json"), encoding="utf-8") as handle:
                pipeline = json.load(handle)
            self.assertEqual(pipeline["input"], "01_input.txt")

            status = subprocess.run(
                [sys.executable, RUNNER, "--outdir", run_dir, "--mode", "status"],
                capture_output=True, text=True,
            )
            self.assertEqual(status.returncode, 0, status.stdout)
            self.assertIn("미검토", status.stdout)
            self.assertIn("-- final.md", status.stdout)

    def test_new_run_deterministic_finishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = _write(tmp, "in.txt", "계획이 됬다.\n")
            runs = os.path.join(tmp, "runs")
            result = subprocess.run(
                [
                    sys.executable, RUNNER, inp,
                    "--new-run", "--mode", "deterministic",
                    "--runs-root", runs,
                    "--purpose", "editorial",
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            run_dir = [ln.split("→", 1)[1].strip() for ln in result.stdout.splitlines() if "run_dir →" in ln][0]
            with open(os.path.join(run_dir, "final.md"), encoding="utf-8") as handle:
                self.assertIn("됐다", handle.read())
            with open(os.path.join(run_dir, "pipeline.json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["stage"], "finish")
            self.assertTrue(os.path.isfile(os.path.join(run_dir, "summary.md")))
            with open(os.path.join(run_dir, "changes.json"), encoding="utf-8") as handle:
                summary = json.load(handle)
            self.assertGreaterEqual(summary["changed"], 1)
            self.assertEqual(summary["changes"][0]["after"], "계획이 됐다.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
