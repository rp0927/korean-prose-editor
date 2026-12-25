#!/usr/bin/env python3
"""목적 팩 로더·추정·CLI 계약 검증."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
PACKS = os.path.join(ROOT, "references", "purpose-packs")
sys.path.insert(0, SCRIPTS)

import document_integrity as integrity  # noqa: E402
import load_purpose as lp  # noqa: E402


class TestLoadPack(unittest.TestCase):
    def test_unknown_id_raises(self):
        with self.assertRaises(ValueError):
            lp.load_pack("not-a-purpose")

    def test_editorial_fields(self):
        pack = lp.load_pack("editorial")
        self.assertEqual(pack["ending"], "한다체")
        self.assertIsNone(pack["target_sentence_chars"])
        self.assertGreaterEqual(len(pack["structure"]), 1)
        self.assertTrue(pack["do_not"])

    def test_all_known_packs_load(self):
        for purpose_id in lp.KNOWN:
            pack = lp.load_pack(purpose_id)
            self.assertEqual(pack["id"], purpose_id)

    def test_paper_has_no_length_target(self):
        pack = lp.load_pack("paper")
        self.assertIsNone(pack["target_sentence_chars"])
        self.assertTrue(any("한계" in item or "제약" in item for item in pack["special"]))
        self.assertTrue(any("참고문헌" in item for item in pack["special"]))

    def test_email_keeps_request_rule(self):
        pack = lp.load_pack("email")
        joined = " ".join(pack["special"] + pack["do_not"])
        self.assertIn("요청", joined)

    def test_report_bok_fields(self):
        pack = lp.load_pack("report-bok")
        self.assertEqual(pack["ending"], "한다체")
        self.assertEqual(pack["target_sentence_chars"], 117)
        joined = " ".join(pack["special"] + pack["do_not"])
        self.assertIn("시사점", joined)
        self.assertIn("면책", joined)
        self.assertIn("합니다체·해요체로 바꾸지 않는다.", pack["do_not"])

    def test_report_bok_structure_cues_match_complete_document(self):
        text = (
            "이 글의 동기와 범위를 먼저 밝힌다. 관찰 결과와 실증을 제시한다. "
            "메커니즘과 한계를 함께 적는다. 시사점은 두 가지다."
        )
        structure = lp.load_pack("report-bok")["structure"]
        self.assertEqual(integrity.scan_structure(text, structure), [])
        without_implication = text.replace("시사점은 두 가지다.", "여기서 글을 마친다.")
        self.assertEqual(len(integrity.scan_structure(without_implication, structure)), 1)


class TestGuess(unittest.TestCase):
    def test_editorial_cue(self):
        purpose, reason = lp.guess_purpose("이 사설은 책임을 묻는다. 정부는 나서야 한다.")
        self.assertEqual(purpose, "editorial")
        self.assertTrue(reason)

    def test_paper_cue(self):
        purpose, _ = lp.guess_purpose("초록. 본 연구는 방법을 제시한다.", name="note.pdf")
        self.assertEqual(purpose, "paper")

    def test_email_reply_cue(self):
        purpose, _ = lp.guess_purpose("회신 드립니다. 첨부파일을 확인해 주세요.")
        self.assertEqual(purpose, "email")

    def test_report_lead_cue(self):
        purpose, _ = lp.guess_purpose("결론부터 말하면 일정은 유지한다.")
        self.assertEqual(purpose, "report")

    def test_report_bok_cue_beats_generic_report(self):
        purpose, _ = lp.guess_purpose("BOK 이슈노트 제2026-20호. 본고는 가계부채 동향 보고서다.")
        self.assertEqual(purpose, "report-bok")

    def test_central_bank_mention_alone_does_not_select_report_bok(self):
        purpose, _ = lp.guess_purpose("한국은행이 기준금리를 동결했습니다. 이번 보고서는 시장 반응을 정리합니다.")
        self.assertEqual(purpose, "report")
        purpose, _ = lp.guess_purpose("한국은행의 결정은 아쉽다. 물가와 고용을 함께 봐야 한다.")
        self.assertEqual(purpose, "column")

    def test_default_column(self):
        purpose, reason = lp.guess_purpose("오늘은 날씨가 좋다. 내일은 비가 온다.")
        self.assertEqual(purpose, "column")
        self.assertIn("default", reason)


class TestPacksHaveNoCopiedProse(unittest.TestCase):
    def test_packs_are_short_rules(self):
        for name in os.listdir(PACKS):
            if not name.endswith(".json") or name.startswith("."):
                continue
            with open(os.path.join(PACKS, name), encoding="utf-8") as handle:
                data = json.load(handle)
            for field in ("prompt",):
                self.assertLess(len(data[field]), 240, name)
            for item in data.get("do_not", []) + data.get("special", []):
                self.assertLess(len(item), 80, item)
                self.assertNotIn("한겨레", item)
                self.assertNotIn("기자", item)


class TestCli(unittest.TestCase):
    def test_bad_id_exits_2(self):
        result = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "load_purpose.py"), "nope"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2)

    def test_run_copyedit_writes_contract(self):
        text = "정부는 대책을 내놓아야 한다. 이건 사설 초안이다.\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write(text)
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
                    "--purpose",
                    "editorial",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with open(os.path.join(outdir, "contract.json"), encoding="utf-8") as handle:
                contract = json.load(handle)
            self.assertEqual(contract["purpose"], "editorial")
            self.assertEqual(contract["ending"], "한다체")
            self.assertFalse(contract["guessed"])
            self.assertTrue(os.path.isfile(os.path.join(outdir, "final.md")))

    def test_run_without_purpose_has_no_contract(self):
        text = "역할이 됐다.\n"
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write(text)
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
            self.assertFalse(os.path.exists(os.path.join(outdir, "contract.json")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
