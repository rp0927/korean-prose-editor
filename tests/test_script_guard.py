#!/usr/bin/env python3
"""이질 글자 정규화·원문 대비 감사."""
from __future__ import annotations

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

import fill_worksheet as fill  # noqa: E402
import remaining as rem  # noqa: E402
import run_copyedit as runner  # noqa: E402
import script_guard as scripts  # noqa: E402


class TestNormalize(unittest.TestCase):
    def test_fullwidth_and_punct(self):
        text, rules = scripts.normalize("역할은 ＡＰＩ。")
        self.assertEqual(text, "역할은 API.")
        self.assertIn("S-NFKC", rules)
        self.assertIn("S-punct", rules)

    def test_prose_normalization_preserves_quotes_code_and_math(self):
        source = '본문 ＡＰＩ。 "인용 ＡＰＩ。" `코드 ＡＰＩ。` $ｘ＋１$'
        text, rules = scripts.normalize_prose(source)
        self.assertEqual(text, '본문 API. "인용 ＡＰＩ。" `코드 ＡＰＩ。` $ｘ＋１$')
        self.assertEqual(rules, ["S-NFKC", "S-punct"])

    def test_multiline_escaped_quotes_and_latex_math_are_preserved(self):
        source = (
            '본문 ＡＰＩ。 "바깥 \\"인용 ＡＰＩ。\\"\n둘째 줄" '
            r'\(수식 Ａ＋１\) \[역활 + Ｂ\]'
        )
        text, rules = scripts.normalize_prose(source)
        self.assertEqual(
            text,
            '본문 API. "바깥 \\"인용 ＡＰＩ。\\"\n둘째 줄" '
            r'\(수식 Ａ＋１\) \[역활 + Ｂ\]',
        )
        self.assertEqual(rules, ["S-NFKC", "S-punct"])

    def test_multiline_commonmark_code_span_is_preserved(self):
        source = "본문 ＡＰＩ。 `foo Ａ\nbar` 뒤 Ｂ。"
        text, rules = scripts.normalize_prose(source)
        self.assertEqual(text, "본문 API. `foo Ａ\nbar` 뒤 B.")
        self.assertEqual(rules, ["S-NFKC", "S-punct"])

    def test_audit_can_skip_normalization_and_still_reject_new_script(self):
        report = scripts.audit("αactin을 측정한다.", "actin을 측정한다.", normalize_target=False)
        self.assertFalse(report["ok"])
        self.assertFalse(report["changed"])
        self.assertTrue(any(item["script"] == "GREEK" for item in report["unexpected"]))

    def test_ellipsis_kept(self):
        text, rules = scripts.normalize("줄임표도… 끝.")
        self.assertEqual(text, "줄임표도… 끝.")
        self.assertEqual(rules, [])

    def test_cyrillic_homoglyph_in_latin_word_is_not_guessed(self):
        mixed = "t\u0435st"
        text, rules = scripts.normalize(mixed)
        self.assertEqual(text, mixed)
        self.assertNotIn("S-homoglyph", rules)

    def test_greek_prefix_next_to_latin_is_not_guessed(self):
        mixed = "αactin"
        text, rules = scripts.normalize(mixed)
        self.assertEqual(text, mixed)
        self.assertNotIn("S-homoglyph", rules)

    def test_cyrillic_word_kept(self):
        text, _ = scripts.normalize("표기는 тест 이다.")
        self.assertIn("тест", text)

    def test_scientific_greek_next_to_hangul_is_kept(self):
        text, rules = scripts.normalize("α값과 ρ값을 비교한다.")
        self.assertEqual(text, "α값과 ρ값을 비교한다.")
        self.assertNotIn("S-homoglyph", rules)

    def test_source_scientific_symbols_survive_pipeline_audit(self):
        for source in (
            "α값과 ρ값을 비교한다.",
            "αactin과 tеst 표기를 보존한다.",
        ):
            with self.subTest(source=source):
                report = scripts.audit(source, source)
                self.assertTrue(report["ok"])
                self.assertEqual(report["normalized"], source)

    def test_new_mixed_script_lookalike_is_rejected_without_rewrite(self):
        cases = (
            ("αactin을 측정한다.", "GREEK"),
            ("tеst를 실행한다.", "CYRILLIC"),
        )
        for target, expected_script in cases:
            with self.subTest(script=expected_script):
                source = "actin을 측정하고 test를 실행한다."
                report = scripts.audit(target, source)
                self.assertFalse(report["ok"])
                self.assertEqual(report["normalized"], target)
                self.assertTrue(
                    any(item["script"] == expected_script for item in report["unexpected"])
                )


class TestAudit(unittest.TestCase):
    def test_source_cjk_allowed(self):
        source = "경제(經濟)를 말한다."
        target = "경제(經濟)를 다시 말한다."
        report = scripts.audit(target, source)
        self.assertTrue(report["ok"])

    def test_new_cjk_rejected(self):
        report = scripts.audit("이것은 問題다.", "이것은 문제다.")
        self.assertFalse(report["ok"])
        self.assertEqual(report["unexpected"][0]["text"], "問題")

    def test_kimi_particle_rejected(self):
        report = scripts.audit("속도的 문제다.", "속도의 문제다.")
        self.assertFalse(report["ok"])
        self.assertIn("的", report["particles"])

    def test_kana_rejected(self):
        report = scripts.audit("안녕하세요 こんにちは", "안녕하세요")
        self.assertTrue(any(item["script"] == "HIRAGANA" for item in report["unexpected"]))

    def test_latin_and_hangul_pass(self):
        report = scripts.audit("OpenAI API를 쓴다.", "도구는 OpenAI 이다.")
        self.assertTrue(report["ok"])


class TestPipeline(unittest.TestCase):
    def test_finish_preserves_structure_and_normalizes_only_prose(self):
        source = (
            "# ＡＰＩ。\n"
            "\n"
            "| 항목 | 값 |\n"
            "| --- | --- |\n"
            "| ＡＰＩ | １。 |\n"
            "\n"
            "~~~text\n"
            "ＡＰＩ。\n"
            "~~~\n"
            "\n"
            '본문의 ＡＰＩ와 "인용 ＡＰＩ", `코드 ＡＰＩ` 및 $ｘ＋１$을 유지한다。\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write(source)
            outdir = os.path.join(tmp, "run")
            rc = runner.main([
                inp, "--outdir", outdir, "--mode", "deterministic", "--purpose", "column",
            ])
            self.assertEqual(rc, 0)
            with open(os.path.join(outdir, "final.md"), encoding="utf-8") as handle:
                final = handle.read()
            self.assertIn("# ＡＰＩ。", final)
            self.assertIn("| ＡＰＩ | １。 |", final)
            self.assertIn("~~~text\nＡＰＩ。\n~~~", final)
            self.assertIn('본문의 API와 "인용 ＡＰＩ", `코드 ＡＰＩ` 및 $ｘ＋１$을 유지한다.', final)
            with open(os.path.join(outdir, "script_audit.json"), encoding="utf-8") as handle:
                self.assertTrue(__import__("json").load(handle)["structure_preserved"])

    def test_fill_fixes_fullwidth(self):
        text, rules = fill.apply_deterministic("그건 ＡＰＩ에요.")
        self.assertEqual(text, "그건 API에요.")
        self.assertIn("S-NFKC", rules)
        self.assertNotIn("G-1", rules)

    def test_import_rejects_new_cjk(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write("속도가 중요하다.\n")
            outdir = os.path.join(tmp, "run")
            self.assertEqual(
                runner.main([
                    inp, "--outdir", outdir, "--mode", "prepare", "--purpose", "column",
                ]),
                0,
            )
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                idx = __import__("json").load(handle)["items"][0]["idx"]
            edits = os.path.join(tmp, "edits.json")
            with open(edits, "w", encoding="utf-8") as handle:
                handle.write(
                    __import__("json").dumps([
                        {"idx": idx, "yun": "速度가 중요하다.", "rule": "P-column"}
                    ], ensure_ascii=False)
                )
            result = rem.apply_edits(outdir, edits)
            self.assertEqual(result["applied"], 0)
            self.assertTrue(any("CJK" in err for err in result["errors"]))

    def test_import_rejects_new_greek_confusable(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write("actin을 측정한다.\n")
            outdir = os.path.join(tmp, "run")
            self.assertEqual(
                runner.main([inp, "--outdir", outdir, "--mode", "prepare", "--purpose", "column"]),
                0,
            )
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                idx = __import__("json").load(handle)["items"][0]["idx"]
            edits = os.path.join(tmp, "edits.json")
            with open(edits, "w", encoding="utf-8") as handle:
                handle.write(
                    __import__("json").dumps([
                        {"idx": idx, "yun": "αactin을 측정한다.", "rule": "P-column"}
                    ], ensure_ascii=False)
                )
            result = rem.apply_edits(outdir, edits)
            self.assertEqual(result["applied"], 0)
            self.assertTrue(any("GREEK" in err for err in result["errors"]))

    def test_import_accepts_normalized_latin(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write("속도가 중요하다.\n")
            outdir = os.path.join(tmp, "run")
            self.assertEqual(
                runner.main([inp, "--outdir", outdir, "--mode", "prepare", "--purpose", "column"]),
                0,
            )
            with open(os.path.join(outdir, "remaining.json"), encoding="utf-8") as handle:
                idx = __import__("json").load(handle)["items"][0]["idx"]
            edits = os.path.join(tmp, "edits.json")
            with open(edits, "w", encoding="utf-8") as handle:
                handle.write(
                    __import__("json").dumps([
                        {"idx": idx, "yun": "속도가 중요하다.", "rule": "변경없음"}
                    ], ensure_ascii=False)
                )
            result = rem.apply_edits(outdir, edits)
            self.assertEqual(result["applied"], 1)
            self.assertEqual(result["errors"], [])

    def test_finish_normalizes_and_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = os.path.join(tmp, "in.txt")
            with open(inp, "w", encoding="utf-8") as handle:
                handle.write("그건 역할이다.\n")
            outdir = os.path.join(tmp, "run")
            self.assertEqual(
                runner.main([
                    inp, "--outdir", outdir, "--mode", "deterministic", "--purpose", "column",
                ]),
                0,
            )
            # Inject leaked CJK into an already finished file.
            final = os.path.join(outdir, "final.md")
            with open(final, "w", encoding="utf-8") as handle:
                handle.write("그건 役割이다.\n")
            rc = runner.audit_scripts(outdir, allow=False)
            self.assertEqual(rc, 5)
            with open(os.path.join(outdir, "script_audit.json"), encoding="utf-8") as handle:
                audit = __import__("json").load(handle)
            self.assertFalse(audit["ok"])

    def test_allow_script_never_bypasses_structure_preservation(self):
        with tempfile.TemporaryDirectory() as outdir:
            with open(os.path.join(outdir, "01_input.txt"), "w", encoding="utf-8") as handle:
                handle.write("문장이다.\n")
            final = os.path.join(outdir, "final.md")
            with open(final, "w", encoding="utf-8") as handle:
                handle.write("문장이다.\n")
            before = [
                {"idx": 1, "kind": "prose", "prefix": "", "core": "문장이다.", "suffix": "\n"}
            ]
            after = [{"idx": 1, "kind": "structure", "raw": "문장이다.\n"}]
            with mock.patch.object(
                runner.seg,
                "segment",
                side_effect=(before, after),
            ):
                rc = runner.audit_scripts(outdir, allow=True)
            self.assertEqual(rc, 5)
            with open(os.path.join(outdir, "script_audit.json"), encoding="utf-8") as handle:
                audit = __import__("json").load(handle)
            self.assertFalse(audit["structure_preserved"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
