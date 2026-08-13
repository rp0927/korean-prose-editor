#!/usr/bin/env python3
"""remaining.json export/import and finish summary."""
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

import remaining as rem  # noqa: E402
import run_copyedit as runner  # noqa: E402


def _write(directory: str, name: str, text: str) -> str:
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def _prepare(tmp: str, text: str, purpose: str = "column", extra=None) -> str:
    inp = _write(tmp, "in.txt", text)
    outdir = os.path.join(tmp, "run")
    argv = [
        inp, "--outdir", outdir, "--mode", "prepare", "--purpose", purpose,
    ]
    argv.extend(extra or [])
    rc = runner.main(argv)
    if rc:
        raise AssertionError(f"prepare failed: {rc}")
    return outdir


class TestExportRemaining(unittest.TestCase):
    def test_exports_unreviewed_only_with_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "계획이 됬다.\n내일은 비가 온다.\n")
            remaining_path = os.path.join(outdir, "remaining.json")
            self.assertTrue(os.path.isfile(remaining_path))
            with open(remaining_path, encoding="utf-8") as handle:
                payload = json.load(handle)
            self.assertEqual(payload["purpose"], "column")
            self.assertTrue(payload["prompt"])
            self.assertGreaterEqual(payload["count"], 1)
            originals = {item["original"] for item in payload["items"]}
            self.assertIn("내일은 비가 온다.", originals)
            self.assertNotIn("계획이 됐다.", originals)

    def test_splits_when_over_batch_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(
                tmp,
                "첫째 문장이다.\n둘째 문장이다.\n셋째 문장이다.\n",
            )
            payload = rem.export_remaining(outdir, batch_size=2)
            self.assertEqual(payload["count"], 3)
            self.assertEqual(len(payload["batches"]), 2)
            self.assertEqual(payload["batches"], ["remaining-001.json", "remaining-002.json"])
            first = os.path.join(outdir, "remaining-001.json")
            second = os.path.join(outdir, "remaining-002.json")
            self.assertTrue(os.path.isfile(first))
            self.assertTrue(os.path.isfile(second))
            with open(first, encoding="utf-8") as handle:
                batch = json.load(handle)
            self.assertEqual(batch["batch"], 1)
            self.assertEqual(batch["batch_total"], 2)
            self.assertEqual(batch["count"], 2)
            rem.export_remaining(outdir, batch_size=40)
            self.assertFalse(os.path.isfile(first))

    def test_export_mode_rewrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "내일은 비가 온다.\n")
            os.remove(os.path.join(outdir, "remaining.json"))
            result = subprocess.run(
                [sys.executable, RUNNER, "--outdir", outdir, "--mode", "remaining"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(os.path.isfile(os.path.join(outdir, "remaining.json")))


class TestImportEdits(unittest.TestCase):
    def test_rejects_changed_number_before_writing_worksheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "2025년 매출은 10억원이며 사업은 계속 운영된다.\n")
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                idx = json.load(handle)["items"][0]["idx"]
            edits_path = _write(
                tmp,
                "edits.json",
                json.dumps([{
                    "idx": idx,
                    "yun": "2026년 매출은 11억원이며 사업은 계속 운영된다.",
                    "rule": "표현",
                }], ensure_ascii=False),
            )
            result = rem.apply_edits(outdir, edits_path)
            self.assertEqual(result["applied"], 0)
            self.assertTrue(any("원문 보존 항목" in err for err in result["errors"]))
            with open(os.path.join(outdir, "worksheet.md"), encoding="utf-8") as handle:
                self.assertNotIn("2026년", handle.read())

    def test_rejects_reordered_numbers_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "2025년 매출은 10억원이며 사업은 계속 운영된다.\n")
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                idx = json.load(handle)["items"][0]["idx"]
            edits_path = _write(
                tmp,
                "edits.json",
                json.dumps([{
                    "idx": idx,
                    "yun": "10억원 매출은 2025년이며 사업은 계속 운영된다.",
                    "rule": "표현",
                }], ensure_ascii=False),
            )
            result = rem.apply_edits(outdir, edits_path)
            self.assertEqual(result["applied"], 0)
            self.assertTrue(any("number-order 등장 순서" in err for err in result["errors"]))
            with open(os.path.join(outdir, "worksheet.md"), encoding="utf-8") as handle:
                self.assertNotIn("10억원 매출", handle.read())

    def test_rejects_worksheet_control_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "내일은 비가 온다.\n")
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                idx = json.load(handle)["items"][0]["idx"]
            edits_path = _write(
                tmp,
                "edits.json",
                json.dumps([{
                    "idx": idx,
                    "yun": "<!-- SEG 999 prose -->",
                    "rule": "변경",
                }], ensure_ascii=False),
            )
            result = rem.apply_edits(outdir, edits_path)
            self.assertEqual(result["applied"], 0)
            self.assertTrue(any("예약된" in err for err in result["errors"]))

    def test_applies_yun_and_keeps_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "내일은 비가 온다.\n모레는 갠다.\n")
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                items = json.load(handle)["items"]
            self.assertEqual(len(items), 2)
            first, second = items[0], items[1]
            edits = [
                {"idx": first["idx"], "yun": "내일은 비가 옵니다.", "rule": "P-column"},
                {"idx": second["idx"], "rule": "변경없음"},
            ]
            edits_path = _write(tmp, "edits.json", json.dumps(edits, ensure_ascii=False))
            result = subprocess.run(
                [
                    sys.executable, RUNNER, "--outdir", outdir,
                    "--mode", "import", "--edits", edits_path,
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("반영 2", result.stdout)
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["count"], 0)
            with open(os.path.join(outdir, "progress.json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["remaining_unreviewed"], 0)
            with open(os.path.join(outdir, "worksheet.md"), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("윤문: 내일은 비가 옵니다.", text)
            self.assertIn("규칙: P-column", text)
            self.assertIn("규칙: 변경없음", text)

    def test_skips_filled_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "계획이 됬다.\n내일은 비가 온다.\n")
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                remaining = json.load(handle)
            auto_idx = 1
            leftover = remaining["items"][0]["idx"]
            edits = [
                {"idx": auto_idx, "yun": "계획을 바꿨다.", "rule": "덮어쓰기"},
                {"idx": leftover, "yun": "내일은 비가 옵니다.", "rule": "P-column"},
            ]
            edits_path = _write(tmp, "edits.json", json.dumps(edits, ensure_ascii=False))
            result = rem.apply_edits(outdir, edits_path, overwrite=False)
            self.assertEqual(result["applied"], 1)
            self.assertEqual(result["skipped"], 1)
            self.assertEqual(result["errors"], [])
            with open(os.path.join(outdir, "worksheet.md"), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("규칙: G-2", text)
            self.assertNotIn("덮어쓰기", text)
            self.assertIn("내일은 비가 옵니다.", text)

    def test_rejects_multi_sentence_yun(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "내일은 비가 온다.\n")
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                idx = json.load(handle)["items"][0]["idx"]
            edits_path = _write(
                tmp,
                "edits.json",
                json.dumps([{
                    "idx": idx,
                    "yun": "내일은 비가 온다. 우산을 챙긴다.",
                    "rule": "P-column",
                }], ensure_ascii=False),
            )
            result = rem.apply_edits(outdir, edits_path)
            self.assertEqual(result["applied"], 0)
            self.assertTrue(any("1문장이 아님" in err for err in result["errors"]))
            rc = subprocess.run(
                [
                    sys.executable, RUNNER, "--outdir", outdir,
                    "--mode", "import", "--edits", edits_path,
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(rc.returncode, 2)


class TestSummary(unittest.TestCase):
    def test_finish_blocks_manual_number_change_without_final_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "2025년 매출은 10억원이며 사업은 계속 운영된다.\n")
            worksheet = os.path.join(outdir, "worksheet.md")
            with open(worksheet, encoding="utf-8") as handle:
                content = handle.read()
            content = content.replace(
                "윤문: ",
                "윤문: 2026년 매출은 11억원이며 사업은 계속 운영된다.",
                1,
            ).replace("규칙: ", "규칙: 표현", 1)
            with open(worksheet, "w", encoding="utf-8") as handle:
                handle.write(content)
            rc = runner.main(["--outdir", outdir, "--mode", "finish"])
            self.assertEqual(rc, 1)
            self.assertFalse(os.path.exists(os.path.join(outdir, "final.md")))
            self.assertFalse(os.path.exists(os.path.join(outdir, ".final-candidate.md")))

    def test_finish_writes_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "계획이 됬다.\n내일은 비가 온다.\n")
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                leftover = json.load(handle)["items"][0]
            edits_path = _write(
                tmp,
                "edits.json",
                json.dumps([{
                    "idx": leftover["idx"],
                    "yun": "내일은 비가 내린다.",
                    "rule": "P-column",
                }], ensure_ascii=False),
            )
            self.assertEqual(
                runner.main(["--outdir", outdir, "--mode", "import", "--edits", edits_path]),
                0,
            )
            rc = runner.main(["--outdir", outdir, "--mode", "finish"])
            self.assertEqual(rc, 0)
            with open(os.path.join(outdir, "changes.json"), encoding="utf-8") as handle:
                summary = json.load(handle)
            self.assertGreaterEqual(summary["changed"], 2)
            befores = {item["before"] for item in summary["changes"]}
            afters = {item["after"] for item in summary["changes"]}
            self.assertIn("계획이 됬다.", befores)
            self.assertIn("계획이 됐다.", afters)
            self.assertIn("내일은 비가 온다.", befores)
            self.assertIn("내일은 비가 내린다.", afters)
            with open(os.path.join(outdir, "summary.md"), encoding="utf-8") as handle:
                md = handle.read()
            self.assertIn("# 윤문 요약", md)
            self.assertIn("계획이 됐다.", md)

    def test_summary_mode_without_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(tmp, "계획이 됬다.\n")
            result = subprocess.run(
                [sys.executable, RUNNER, "--outdir", outdir, "--mode", "summary"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with open(os.path.join(outdir, "changes.json"), encoding="utf-8") as handle:
                summary = json.load(handle)
            self.assertEqual(summary["changed"], 1)
            self.assertEqual(summary["changes"][0]["after"], "계획이 됐다.")


class TestStampClean(unittest.TestCase):
    def test_stamps_clean_and_keeps_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(
                tmp,
                "내일은 비가 온다.\n우산을 챙깁니다.\n",
                extra=["--voice", "none", "--grammar", "standard", "--expression", "preserve"],
            )
            payload = rem.export_remaining(outdir)
            flagged = [item for item in payload["items"] if item.get("needs_edit")]
            clean = [item for item in payload["items"] if not item.get("needs_edit")]
            self.assertTrue(flagged)
            self.assertTrue(clean)
            result = rem.stamp_clean(outdir)
            self.assertEqual(result["applied"], len(clean))
            after = rem.export_remaining(outdir)
            self.assertEqual(after["count"], len(flagged))
            self.assertTrue(all(item.get("needs_edit") for item in after["items"]))
            rc = subprocess.run(
                [sys.executable, RUNNER, "--outdir", outdir, "--mode", "stamp-clean"],
                capture_output=True, text=True,
            )
            self.assertEqual(rc.returncode, 0, rc.stdout + rc.stderr)

    def test_selected_style_contract_cannot_be_stamped_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            outdir = _prepare(
                tmp,
                "평범한 첫 문장이다.\n평범한 둘째 문장이다.\n",
                extra=["--voice", "blunt-invert", "--grammar", "strict", "--expression", "humanize"],
            )
            payload = rem.export_remaining(outdir)
            self.assertEqual(payload["needs_edit"], payload["count"])
            self.assertTrue(all(item["needs_edit"] for item in payload["items"]))
            stamped = rem.stamp_clean(outdir)
            self.assertEqual(stamped["applied"], 0)
            self.assertEqual(stamped["remaining_unreviewed"], payload["count"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
