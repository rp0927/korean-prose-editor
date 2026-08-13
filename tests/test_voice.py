#!/usr/bin/env python3
"""추상 어투 팩·계약 주입 검증."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
PACKS = os.path.join(ROOT, "references", "voice-packs")
RUNNER = os.path.join(SCRIPTS, "run_copyedit.py")
sys.path.insert(0, SCRIPTS)

import load_purpose as lp  # noqa: E402
import load_voice as lv  # noqa: E402


class TestVoicePacks(unittest.TestCase):
    def test_all_packs_load(self):
        ids = lv.known_ids()
        self.assertGreaterEqual(len(ids), 16)
        for voice_id in ids:
            pack = lv.load_pack(voice_id)
            self.assertEqual(pack["id"], voice_id)
            self.assertGreaterEqual(len(pack["traits"]), 3)
            self.assertTrue(pack["label"])
            self.assertTrue(pack["summary"])
            self.assertIsNone(pack.get("target_sentence_chars"))
            self.assertNotIn("rt ", pack.get("source_note", "").lower())

    def test_named_identity_alias_is_not_supported(self):
        with self.assertRaises(ValueError):
            lv.load_pack("famous-investor")

    def test_unknown_raises(self):
        with self.assertRaises(ValueError):
            lv.load_pack("not-a-voice")

    def test_packs_are_compact_and_block_identity_imitation(self):
        for name in os.listdir(PACKS):
            if not name.endswith(".json") or name.startswith("."):
                continue
            with open(os.path.join(PACKS, name), encoding="utf-8") as handle:
                data = json.load(handle)
            self.assertLess(len(data["prompt"]), 240, name)
            for item in data["do_not"] + data["moves"] + data["avoid"]:
                self.assertLess(len(item), 80, item)
            self.assertTrue(any("인물" in item for item in data["do_not"]), name)


class TestGuessVoice(unittest.TestCase):
    def test_number_cues_win(self):
        report = lv.guess_voice("전년 대비 증가율은 18%다. 측정 기준도 같다.")
        self.assertEqual(report["id"], "number-first")
        self.assertEqual(report["label"], "수치 근거")
        self.assertIn("측정 기준", report["reason"])

    def test_invert_cues_win(self):
        report = lv.guess_voice("결론부터 적는다. 실패 조건도 함께 확인한다.")
        self.assertEqual(report["id"], "blunt-invert")

    def test_ship_cues_win(self):
        report = lv.guess_voice("현재 상태를 적고 다음 행동은 검토 완료로 정한다.")
        self.assertEqual(report["id"], "ship-short")

    def test_no_cues(self):
        report = lv.guess_voice("내일은 비가 온다. 모레는 갠다.")
        self.assertIsNone(report["id"])
        self.assertEqual(report["reason"], "단서 없음")

    def test_purpose_bias_does_not_invent_hits(self):
        report = lv.guess_voice("내일은 비가 온다.", purpose="column")
        self.assertIsNone(report["id"])

    def test_auto_applies_and_none_skips(self):
        contract = lp.build_contract("report", text="보고합니다.")
        applied = lv.apply_voice(
            contract, "auto", text="전년 대비 증가율은 8%다. 측정 기준도 같다."
        )
        self.assertEqual(applied["voice"], "number-first")
        self.assertTrue(applied["voice_guessed"])
        skipped = lv.apply_voice(
            contract, "none", text="전년 대비 증가율은 8%다. 측정 기준도 같다."
        )
        self.assertNotIn("voice", skipped)
        self.assertEqual(skipped["voice_report"]["id"], "number-first")


class TestApplyVoice(unittest.TestCase):
    def test_merges_into_purpose_contract(self):
        contract = lp.build_contract("column", text="칼럼 초안이다.")
        merged = lv.apply_voice(contract, "ship-short")
        self.assertEqual(merged["voice"], "ship-short")
        self.assertEqual(merged["voice_label"], "다음 행동")
        self.assertIn("다음 행동", merged["prompt"])
        self.assertEqual(merged["purpose"], "column")
        self.assertEqual(merged["ending"], "한다체")
        self.assertIsNone(merged["target_sentence_chars"])
        self.assertTrue(any("인물" in item for item in merged["do_not"]))

    def test_none_leaves_contract(self):
        contract = lp.build_contract("report", text="보고합니다.")
        same = lv.apply_voice(contract, "none")
        self.assertNotIn("voice", same)


class TestCli(unittest.TestCase):
    def test_list_prints_labels(self):
        result = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "load_voice.py"), "--list"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("folk-analogy", result.stdout)
        self.assertIn("개념 비교", result.stdout)

    def test_bad_id_exits_2(self):
        result = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "load_voice.py"), "nope"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2)

    def test_run_copyedit_writes_voice_on_remaining(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write("내일은 비가 온다.\n")
            outdir = os.path.join(tmp, "run")
            result = subprocess.run(
                [
                    sys.executable, RUNNER, inp,
                    "--outdir", outdir, "--mode", "prepare",
                    "--purpose", "column", "--voice", "number-first",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("수치 근거", result.stdout)
            with open(os.path.join(outdir, "contract.json"), encoding="utf-8") as handle:
                contract = json.load(handle)
            self.assertEqual(contract["voice"], "number-first")
            self.assertEqual(contract["voice_label"], "수치 근거")
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                remaining = json.load(handle)
            self.assertEqual(remaining["voice"], "number-first")
            self.assertIn("수치 근거", remaining["prompt"])

    def test_auto_writes_suggest_and_applies(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write("전년 대비 증가율은 12%다. 측정 기준도 같다.\n내일은 비가 온다.\n")
            outdir = os.path.join(tmp, "run")
            result = subprocess.run(
                [
                    sys.executable, RUNNER, inp,
                    "--outdir", outdir, "--mode", "prepare",
                    "--purpose", "report", "--voice", "auto",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("어투 적용", result.stdout)
            self.assertIn("수치 근거", result.stdout)
            self.assertIn("문장 어투 제안", result.stdout)
            with open(os.path.join(outdir, "contract.json"), encoding="utf-8") as handle:
                contract = json.load(handle)
            self.assertEqual(contract["voice"], "number-first")
            self.assertTrue(contract["voice_guessed"])
            with open(os.path.join(outdir, "voice_suggest.json"), encoding="utf-8") as handle:
                suggest = json.load(handle)
            self.assertEqual(suggest["id"], "number-first")
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                remaining = json.load(handle)
            voices = {item["idx"]: item.get("voice_suggest") for item in remaining["items"]}
            self.assertIn("number-first", voices.values())

    def test_cli_auto_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "draft.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("전제와 사실을 나눈다. 검증 가능한 질문으로 바꾼다.\n")
            result = subprocess.run(
                [
                    sys.executable, os.path.join(SCRIPTS, "load_voice.py"),
                    "auto", "--text-file", path, "--json",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["id"], "calm-reframe")
            self.assertEqual(report["label"], "전제 점검")


if __name__ == "__main__":
    unittest.main(verbosity=2)
