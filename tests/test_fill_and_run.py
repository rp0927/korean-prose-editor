#!/usr/bin/env python3
"""결정적 1차 채움·미검토 가드·run_copyedit 실행기 검증."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import fill_worksheet as fill  # noqa: E402
import reassemble as rea  # noqa: E402
import segment as seg  # noqa: E402


def _write(directory: str, name: str, text: str) -> str:
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


class TestDeterministicFixes(unittest.TestCase):
    def test_ambiguous_words_and_particles_are_never_auto_changed(self):
        cases = (
            "열쇠는 가방 안에요.",
            "모임 장소는 3층에요.",
            "참석자들께 자료를 보낸다.",
            "달성군 구지면에 간다.",
            "구지초등학교와 금새식당에 희안 씨가 왔다.",
        )
        for source in cases:
            with self.subTest(source=source):
                updated, rules = fill.apply_deterministic(source)
                self.assertEqual(updated, source)
                self.assertEqual(rules, [])

    def test_quotes_inline_code_and_math_are_not_corrected(self):
        source = '예시는 `됬`이다. 그는 "역활"이라고 쓰고 $역활+1$을 남겼다.'
        updated, rules = fill.apply_deterministic(source)
        self.assertEqual(updated, source)
        self.assertEqual(rules, [])

    def test_safe_typos(self):
        text, rules = fill.apply_deterministic("그 계획은 됬어요.")
        self.assertEqual(text, "그 계획은 됐어요.")
        self.assertEqual(rules, ["G-2"])

    def test_eyo_forms_remain_human_review_candidates(self):
        source = "그건 제꺼에요. 아니에요. 학생이에요. 장소는 3층에요."
        text, rules = fill.apply_deterministic(source)
        self.assertEqual(text, source)
        self.assertEqual(rules, [])


class TestUnreviewedGuard(unittest.TestCase):
    def test_empty_worksheet_fails(self):
        text = "오늘은 날씨가 좋다. 내일은 비가 온다.\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = _write(tmp, "in.txt", text)
            self.assertEqual(seg.main([inp, "--outdir", tmp]), 0)
            rc = rea.main([
                os.path.join(tmp, "segments.json"),
                os.path.join(tmp, "worksheet.md"),
                "--out", os.path.join(tmp, "final.md"),
            ])
            self.assertEqual(rc, 4)
            self.assertFalse(os.path.exists(os.path.join(tmp, "final.md")))

    def test_allow_unreviewed_keeps_original(self):
        text = "오늘은 날씨가 좋다.\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = _write(tmp, "in.txt", text)
            self.assertEqual(seg.main([inp, "--outdir", tmp]), 0)
            rc = rea.main([
                os.path.join(tmp, "segments.json"),
                os.path.join(tmp, "worksheet.md"),
                "--out", os.path.join(tmp, "final.md"),
                "--allow-unreviewed",
            ])
            self.assertEqual(rc, 0)
            with open(os.path.join(tmp, "final.md"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text)


class TestFillWorksheet(unittest.TestCase):
    def test_structure_header_does_not_capture_following_prose(self):
        text = "# 제목\n\n계획이 됬다.\n"
        worksheet = seg.build_worksheet(seg.segment(text))
        filled, progress = fill.fill_worksheet(worksheet, mark_rest_unchanged=True)
        self.assertEqual(progress["prose"], 1)
        self.assertEqual(progress["auto_fixed"], 1)
        self.assertIn("윤문: 계획이 됐다.", filled)

    def test_fills_typo_and_stamps_rest(self):
        text = "계획이 됬다. 내일은 비가 온다.\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = _write(tmp, "in.txt", text)
            self.assertEqual(seg.main([inp, "--outdir", tmp]), 0)
            wp = os.path.join(tmp, "worksheet.md")
            with open(wp, encoding="utf-8") as handle:
                filled, progress = fill.fill_worksheet(
                    handle.read(), mark_rest_unchanged=True
                )
            self.assertEqual(progress["auto_fixed"], 1)
            self.assertEqual(progress["stamped_unchanged"], 1)
            self.assertEqual(progress["remaining_unreviewed"], 0)
            with open(wp, "w", encoding="utf-8") as handle:
                handle.write(filled)
            rc = rea.main([
                os.path.join(tmp, "segments.json"),
                wp,
                "--out", os.path.join(tmp, "final.md"),
            ])
            self.assertEqual(rc, 0)
            with open(os.path.join(tmp, "final.md"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "계획이 됐다. 내일은 비가 온다.\n")


class TestRunCopyedit(unittest.TestCase):
    def test_deterministic_mode_fixes_and_finishes(self):
        text = "계획이 됬어요.\n헤더는 그대로다.\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = _write(tmp, "in.txt", text)
            outdir = os.path.join(tmp, "run")
            result = subprocess.run(
                [
                    sys.executable,
                    os.path.join(SCRIPTS, "run_copyedit.py"),
                    inp,
                    "--outdir",
                    outdir,
                    "--mode",
                    "deterministic",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with open(os.path.join(outdir, "final.md"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "계획이 됐어요.\n헤더는 그대로다.\n")
            with open(os.path.join(outdir, "progress.json"), encoding="utf-8") as handle:
                progress = json.load(handle)
            self.assertEqual(progress["remaining_unreviewed"], 0)
            self.assertGreaterEqual(progress["auto_fixed"], 1)

    def test_prepare_leaves_unreviewed_and_finish_fails(self):
        text = "내일은 비가 온다.\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = _write(tmp, "in.txt", text)
            outdir = os.path.join(tmp, "run")
            prepare = subprocess.run(
                [
                    sys.executable,
                    os.path.join(SCRIPTS, "run_copyedit.py"),
                    inp,
                    "--outdir",
                    outdir,
                    "--mode",
                    "prepare",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(prepare.returncode, 0, prepare.stdout + prepare.stderr)
            finish = subprocess.run(
                [
                    sys.executable,
                    os.path.join(SCRIPTS, "run_copyedit.py"),
                    "--outdir",
                    outdir,
                    "--mode",
                    "finish",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(finish.returncode, 4, finish.stdout + finish.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
