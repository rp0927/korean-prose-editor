#!/usr/bin/env python3
"""Completeness leftovers and stance oscillation checks."""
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
sys.path.insert(0, SCRIPTS)

import document_integrity as di  # noqa: E402
import remaining as rem  # noqa: E402
import run_copyedit as runner  # noqa: E402


def _write(directory: str, name: str, text: str) -> str:
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


class PlaceholderTests(unittest.TestCase):
    def test_new_placeholder_fails(self):
        report = di.scan_text("결과는 TBD이다.", baseline="결과는 내일 공개한다.")
        self.assertTrue(report["fail"])
        self.assertEqual(report["counts"]["placeholders"], 1)
        self.assertTrue(report["completeness"][0]["introduced"])

    def test_source_placeholder_is_warning_only(self):
        text = "일정은 (확인 필요)로 남긴다."
        report = di.scan_text(text, baseline=text)
        self.assertFalse(report["fail"])
        self.assertTrue(report["warn"])
        self.assertFalse(report["completeness"][0]["introduced"])
        self.assertEqual(report["completeness"][0]["severity"], "warn")


class OscillationTests(unittest.TestCase):
    def test_same_topic_poles_are_reported(self):
        text = "제출은 필수다.\n제출은 선택이다."
        report = di.scan_text(text)
        self.assertEqual(len(report["oscillation"]), 1)
        finding = report["oscillation"][0]
        self.assertEqual(finding["topic"], "제출")
        self.assertEqual(finding["id"], "O-obligation")

    def test_explicit_contrast_is_not_oscillation(self):
        text = "제출은 필수가 아니라 선택이다."
        report = di.scan_text(text)
        self.assertEqual(report["oscillation"], [])

    def test_different_topics_are_not_oscillation(self):
        text = "매출은 증가했다.\n인력은 감소했다."
        report = di.scan_text(text)
        self.assertEqual(report["oscillation"], [])


class StructureTests(unittest.TestCase):
    def test_empty_heading_is_warning(self):
        report = di.scan_text("# 결론\n\n# 다음\n본문이 있다.")
        labels = [item["label"] for item in report["completeness"] if item["id"] == "C-empty-heading"]
        self.assertIn("# 결론", labels)

    def test_missing_structure_cue(self):
        text = "첫째 문장이다. 둘째 문장이다. 셋째 문장이다. 넷째 문장이다."
        report = di.scan_text(text, structure=["요청", "기한"])
        ids = [item["id"] for item in report["completeness"]]
        self.assertIn("C-structure", ids)

    def test_short_text_skips_structure(self):
        report = di.scan_text("날씨가 좋다.", structure=["요청", "기한"])
        ids = [item["id"] for item in report["completeness"]]
        self.assertNotIn("C-structure", ids)


class PipelineTests(unittest.TestCase):
    def test_finish_rejects_new_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = "일정을 내일 공개한다.\n"
            inp = _write(tmp, "in.txt", source)
            outdir = os.path.join(tmp, "run")
            rc = runner.main(
                [inp, "--outdir", outdir, "--mode", "prepare", "--purpose", "column"]
            )
            self.assertEqual(rc, 0)
            edits = [{"idx": 1, "yun": "일정은 (확인 필요)로 공개한다.", "rule": "C-1"}]
            applied = rem.apply_edits(
                outdir,
                _write(tmp, "edits.json", json.dumps(edits)),
                overwrite=True,
            )
            self.assertEqual(applied["applied"], 1, applied)
            rem.stamp_clean(outdir)
            rc = runner.main(["--outdir", outdir, "--mode", "finish"])
            self.assertEqual(rc, 1)
            with open(os.path.join(outdir, "pipeline.json"), encoding="utf-8") as handle:
                pipeline = json.load(handle)
            self.assertEqual(pipeline["stage"], "failed")
            self.assertIn("완전성", pipeline.get("error") or "")
            self.assertFalse(os.path.isfile(os.path.join(outdir, "final.md")))

    def test_remaining_prompt_lists_needs_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = _write(tmp, "in.txt", "계획이 됬다.\n내일은 비가 온다.\n")
            outdir = os.path.join(tmp, "run")
            rc = runner.main(
                [inp, "--outdir", outdir, "--mode", "prepare", "--purpose", "column"]
            )
            self.assertEqual(rc, 0)
            rc = runner.main(["--outdir", outdir, "--mode", "remaining", "--emit-prompt"])
            self.assertEqual(rc, 0)
            prompt_path = os.path.join(outdir, "remaining-prompt.md")
            self.assertTrue(os.path.isfile(prompt_path))
            with open(prompt_path, encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("edits.json", text)
            self.assertIn("변경없음", text)
            self.assertIn("손볼 칸", text)


class CliTests(unittest.TestCase):
    def test_cli_json_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(tmp, "doc.txt", "상태는 TBD이다.")
            result = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "document_integrity.py"), path, "--json"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 1)
            payload = json.loads(result.stdout)
            self.assertTrue(payload["fail"])


if __name__ == "__main__":
    unittest.main()
