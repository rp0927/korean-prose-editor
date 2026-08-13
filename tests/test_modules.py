#!/usr/bin/env python3
"""맞춤법·표현·형식 레이어와 초안 골격."""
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

import draft_outline as draft  # noqa: E402
import load_module as mods  # noqa: E402
import load_purpose as lp  # noqa: E402


class TestLayerPacks(unittest.TestCase):
    def test_all_layer_packs_load(self):
        for layer_id in ("grammar", "expression", "format"):
            ids = mods.known_ids(layer_id)
            self.assertGreaterEqual(len(ids), 3, layer_id)
            for pack_id in ids:
                pack = mods.load_pack(layer_id, pack_id)
                self.assertEqual(pack["layer"], layer_id)
                self.assertGreaterEqual(len(pack["traits"]), 2)
                self.assertNotIn("유기다", pack.get("prompt", ""))

    def test_unknown_raises(self):
        with self.assertRaises(ValueError):
            mods.load_pack("grammar", "nope")


class TestGuess(unittest.TestCase):
    def test_typos_pick_strict(self):
        report = mods.guess_layer("grammar", "그 역활이 됬어요. 할께요.")
        self.assertEqual(report["id"], "strict")
        self.assertEqual(report["label"], "맞춤법 엄격")

    def test_translationese_picks_humanize(self):
        report = mods.guess_layer("expression", "핵심은 성장에 있어서 중요한 점은 속도다.")
        self.assertEqual(report["id"], "humanize")

    def test_email_cues_pick_format(self):
        report = mods.guess_layer(
            "format",
            "받는이: 김과장\n검토 부탁합니다.\n제목: 일정 확인",
            purpose="email",
        )
        self.assertEqual(report["id"], "email-brief")
        self.assertEqual(report["label"], "메일 초안")

    def test_purpose_fallback_format(self):
        report = mods.guess_layer("format", "오늘은 날씨가 좋다.", purpose="report")
        self.assertEqual(report["id"], "report-memo")

    def test_explicit_purpose_wins_over_conflicting_cues(self):
        text = "지금 당장 지어야 한다. 시장 전체를 설득해야 한다."
        paper = mods.guess_layer("format", text, purpose="paper")
        column = mods.guess_layer("format", text, purpose="column")
        self.assertEqual(paper["id"], "paper-note")
        self.assertEqual(column["id"], "column-arc")
        self.assertTrue(paper["purpose_bound"])

    def test_no_cue_grammar_falls_back(self):
        report = mods.guess_layer("grammar", "내일은 비가 온다.")
        self.assertEqual(report["id"], "standard")
        self.assertTrue(report["fallback"])


class TestApplyAndDraft(unittest.TestCase):
    def test_duplicate_matching_headings_preserve_every_body(self):
        slots, leftover = draft.assign_slots(
            "## 근거\n첫째\n\n## 근거\n둘째",
            [{"id": "evidence", "title": "근거", "hint": ""}],
        )
        self.assertEqual(slots[0]["body"], "첫째\n\n둘째")
        self.assertEqual(leftover, "")

    def test_apply_all_writes_three_layers(self):
        contract = lp.build_contract("email", text="받는이: 팀장\n요청 드립니다.")
        merged = mods.apply_all(
            contract,
            {"grammar": "auto", "expression": "auto", "format": "auto"},
            text="받는이: 팀장\n요청 드립니다. 검토 부탁합니다.",
        )
        self.assertEqual(merged["format"], "email-brief")
        self.assertTrue(merged["format_outline"])
        self.assertIn("grammar", merged)
        self.assertIn("expression", merged)

    def test_draft_writes_outline(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "01_input.txt"), "w", encoding="utf-8") as handle:
                handle.write("받는이: 팀장\n일정 조정이 필요합니다. 검토 부탁합니다.\n")
            contract = lp.build_contract("email", text="검토 부탁합니다.")
            contract = mods.apply_layer(contract, "format", "email-brief")
            with open(os.path.join(tmp, "contract.json"), "w", encoding="utf-8") as handle:
                json.dump(contract, handle)
            payload = draft.build(tmp)
            self.assertEqual(payload["format"], "email-brief")
            self.assertGreaterEqual(len(payload["slots"]), 5)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "outline.md")))
            self.assertTrue(os.path.isfile(os.path.join(tmp, "draft.md")))
            self.assertTrue(os.path.isfile(os.path.join(tmp, "slots.json")))
            with open(os.path.join(tmp, "outline.md"), encoding="utf-8") as handle:
                md = handle.read()
            self.assertIn("제목", md)
            self.assertIn("요청", md)

    def test_runner_prepare_and_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write("그 역활이 됬어요.\n핵심은 속도에 있어서다.\n")
            outdir = os.path.join(tmp, "run")
            result = subprocess.run(
                [
                    sys.executable, RUNNER, inp,
                    "--outdir", outdir, "--mode", "prepare",
                    "--purpose", "column",
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("맞춤법 적용", result.stdout)
            self.assertIn("표현 적용", result.stdout)
            self.assertIn("형식 적용", result.stdout)
            with open(os.path.join(outdir, "contract.json"), encoding="utf-8") as handle:
                contract = json.load(handle)
            self.assertEqual(contract["grammar"], "strict")
            self.assertEqual(contract["expression"], "humanize")
            self.assertTrue(os.path.isfile(os.path.join(outdir, "module_suggest.json")))
            draft_run = subprocess.run(
                [sys.executable, RUNNER, "--outdir", outdir, "--mode", "draft"],
                capture_output=True, text=True,
            )
            self.assertEqual(draft_run.returncode, 0, draft_run.stdout + draft_run.stderr)
            self.assertTrue(os.path.isfile(os.path.join(outdir, "outline.md")))

    def test_direct_draft_mode_snapshots_and_uses_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write("## 근거\n첫째 자료다.\n\n## 결론\n따라서 진행한다.\n")
            outdir = os.path.join(tmp, "run")
            result = subprocess.run(
                [
                    sys.executable, RUNNER, inp, "--outdir", outdir,
                    "--mode", "draft", "--purpose", "report",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with open(os.path.join(outdir, "01_input.txt"), encoding="utf-8") as handle:
                self.assertIn("첫째 자료다.", handle.read())
            with open(os.path.join(outdir, "slots.json"), encoding="utf-8") as handle:
                payload = json.load(handle)
            combined = "\n".join(
                [slot.get("body", "") for slot in payload["slots"]]
                + [payload.get("leftover", "")]
            )
            self.assertIn("첫째 자료다.", combined)
            self.assertIn("따라서 진행한다.", combined)

    def test_import_slots_rewrites_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "01_input.txt"), "w", encoding="utf-8") as handle:
                handle.write("일정 조정이 필요합니다.\n")
            contract = lp.build_contract("email", text="일정 조정이 필요합니다.")
            contract = mods.apply_layer(contract, "format", "email-brief")
            with open(os.path.join(tmp, "contract.json"), "w", encoding="utf-8") as handle:
                json.dump(contract, handle)
            draft.build(tmp)
            slots_path = os.path.join(tmp, "slots.json")
            with open(slots_path, encoding="utf-8") as handle:
                payload = json.load(handle)
            payload["slots"][0]["body"] = "일정 조율 요청"
            payload["slots"][4]["body"] = "이번 주 금요일까지 회신 부탁드립니다."
            with open(slots_path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
            result = draft.apply_slots(tmp)
            self.assertEqual(result["filled"], 2)
            with open(os.path.join(tmp, "draft.md"), encoding="utf-8") as handle:
                md = handle.read()
            self.assertIn("일정 조율 요청", md)
            self.assertIn("금요일까지", md)

    def test_import_slots_rejects_malformed_schema_without_overwrite(self):
        payloads = (
            {"slots": []},
            {"format": "report-memo", "slots": "oops"},
            {"format": "report-memo", "slots": [{}]},
            {
                "format": "report-memo",
                "slots": [{"id": "x", "title": "제목", "hint": "", "body": "앞\x00뒤"}],
            },
            {
                "format": "report-memo",
                "slots": [{"id": "x", "title": "제목", "hint": "", "body": "앞\u202e뒤"}],
            },
            {
                "format": "report-memo",
                "slots": [{"id": "x", "title": "제목", "hint": "", "body": "앞\u2028뒤"}],
            },
        )
        for number, payload in enumerate(payloads):
            with self.subTest(payload=payload), tempfile.TemporaryDirectory() as tmp:
                original = os.path.join(tmp, "slots.json")
                with open(original, "w", encoding="utf-8") as handle:
                    json.dump(
                        {"format": "report-memo", "slots": [], "leftover": "보존"},
                        handle,
                        ensure_ascii=False,
                    )
                malformed = os.path.join(tmp, f"bad-{number}.json")
                with open(malformed, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, ensure_ascii=False)
                with open(original, encoding="utf-8") as handle:
                    before = handle.read()
                result = subprocess.run(
                    [
                        sys.executable, RUNNER, "--outdir", tmp,
                        "--mode", "import-slots", "--edits", malformed,
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)
                with open(original, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), before)
                with open(os.path.join(tmp, "pipeline.json"), encoding="utf-8") as handle:
                    state = json.load(handle)
                self.assertEqual(state["stage"], "failed")
                self.assertEqual(state["exit_code"], 2)
                self.assertTrue(state["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
