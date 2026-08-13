#!/usr/bin/env python3
"""Regression tests for exact reference and non-Latin source preservation."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
VERIFY = os.path.join(SCRIPTS, "verify_consistency.py")
sys.path.insert(0, SCRIPTS)

import script_guard  # noqa: E402
import verify_consistency as consistency  # noqa: E402


class ReferenceNormalizationTests(unittest.TestCase):
    def test_url_and_angle_autolink_are_byte_exact_during_normalization(self):
        source = (
            "URL https://example.com/Ａ_(B). "
            "링크 <custom:Ａ>와 <https://example.com/Ｂ> 밖 ＡＰＩ。"
        )
        normalized, rules = script_guard.normalize_prose(source)
        self.assertEqual(
            normalized,
            "URL https://example.com/Ａ_(B). "
            "링크 <custom:Ａ>와 <https://example.com/Ｂ> 밖 API.",
        )
        self.assertEqual(rules, ["S-NFKC", "S-punct"])

    def test_other_reference_tokens_are_not_normalized(self):
        source = (
            "user@ｅxample.com mailto:user@ｅxample.com "
            "[문서](docs/ＡＰＩ.md) /etc/ＡＰＩ @Ａlice 010-１２３４-５６７８ 밖 Ａ。"
        )
        normalized, _rules = script_guard.normalize_prose(source)
        self.assertEqual(
            normalized,
            "user@ｅxample.com mailto:user@ｅxample.com "
            "[문서](docs/ＡＰＩ.md) /etc/ＡＰＩ @Ａlice 010-１２３４-５６７８ 밖 A.",
        )


class ExactReferenceTests(unittest.TestCase):
    def assertChanged(self, before: str, after: str, kind: str) -> None:
        findings = consistency.check_preserved(before, after)
        self.assertIn(kind, {finding["kind"] for finding in findings}, findings)

    def test_reference_kind_changes_are_detected(self):
        cases = (
            ("https://example.com/Ａ.", "https://example.com/A!", "url"),
            ("mailto:user@example.com", "mailto:admin@example.com", "mailto"),
            ("user@example.com", "admin@example.com", "email"),
            ("[문서](docs/api.md)", "[문서](docs/auth.md)", "link-destination"),
            ("/etc/passwd", "/tmp/passwd", "path"),
            ("docs/api.md", "docs/auth.md", "path"),
            ("담당 @alice", "담당 @bob", "handle"),
            ("010-1234-5678", "010-9876-5432", "phone"),
            ("<custom:Ａ>", "<custom:A>", "generic-autolink"),
        )
        for before, after, kind in cases:
            with self.subTest(kind=kind):
                self.assertChanged(before, after, kind)

    def test_outer_punctuation_and_korean_endings_are_not_part_of_reference(self):
        cases = (
            ("링크는 https://example.com이다.", "링크는 https://example.com입니다!"),
            ("경로는 /etc/passwd다.", "경로는 /etc/passwd입니다!"),
            ("문서는 docs/api.md다.", "문서는 docs/api.md입니다!"),
            ("메일은 user@example.com이다.", "메일은 user@example.com입니다!"),
        )
        for before, after in cases:
            with self.subTest(before=before):
                self.assertEqual(consistency.check_preserved(before, after), [])

    def test_balanced_url_parenthesis_is_part_of_url(self):
        self.assertChanged(
            "<https://example.com/A_(B)>",
            "<https://example.com/A_(C)>",
            "url",
        )

    def test_reference_link_labels_and_definitions_are_protected(self):
        before = "[설명][docs]을 본다.\n\n[docs]: https://example.com/guide\n"
        after = "[설명][auth]을 본다.\n\n[auth]: https://example.com/guide\n"
        findings = consistency.check_preserved(before, after)
        self.assertIn("reference-label", {item["kind"] for item in findings})

    def test_reference_order_is_protected(self):
        before = "user@a.example 다음 admin@b.example"
        after = "admin@b.example 다음 user@a.example"
        findings = consistency.check_preserved(before, after)
        self.assertIn("email-order", {item["kind"] for item in findings})

    def test_unchanged_references_and_nested_literal_tokens_pass(self):
        text = (
            '"https://example.com/Ａ user@example.com" '
            "`docs/api.md` $x+y$ \\(a+b\\) @alice 010-1234-5678"
        )
        self.assertEqual(consistency.check_preserved(text, text), [])


class ScriptRunTests(unittest.TestCase):
    def test_existing_non_latin_run_count_text_and_order_are_exact(self):
        cases = (
            ("α 다음 β", "β 다음 α", "script-run-order"),
            ("тест 다음 код", "код 다음 тест", "script-run-order"),
            ("漢字 다음 仮名", "漢語 다음 仮名", "script-run"),
            ("かな 다음 カナ", "カナ 다음 かな", "script-run-order"),
        )
        for before, after, kind in cases:
            with self.subTest(before=before):
                self.assertChanged(before, after, kind)

    def assertChanged(self, before: str, after: str, kind: str) -> None:
        findings = consistency.check_preserved(before, after)
        self.assertIn(kind, {finding["kind"] for finding in findings}, findings)

    def test_allow_script_change_skips_only_script_run_inventory(self):
        self.assertEqual(
            consistency.check_preserved(
                "actin을 측정한다.",
                "αactin을 측정한다.",
                allow_script_change=True,
            ),
            [],
        )
        findings = consistency.check_preserved(
            "https://example.com/a",
            "https://example.com/b α",
            allow_script_change=True,
        )
        self.assertIn("url", {item["kind"] for item in findings})
        self.assertNotIn("script-run", {item["kind"] for item in findings})

    def test_cli_allow_script_has_the_same_narrow_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            before = os.path.join(directory, "before.md")
            after = os.path.join(directory, "after.md")
            with open(before, "w", encoding="utf-8") as handle:
                handle.write("actin을 측정한다.\n")
            with open(after, "w", encoding="utf-8") as handle:
                handle.write("αactin을 측정한다.\n")
            blocked = subprocess.run(
                [sys.executable, VERIFY, after, "--before", before, "--no-english"],
                capture_output=True,
                text=True,
            )
            allowed = subprocess.run(
                [
                    sys.executable,
                    VERIFY,
                    after,
                    "--before",
                    before,
                    "--no-english",
                    "--allow-script",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(blocked.returncode, 1, blocked.stdout + blocked.stderr)
            self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)


class KoreanNumberBoundaryTests(unittest.TestCase):
    def test_native_and_compound_korean_numbers_are_protected(self):
        cases = (
            ("인원은 스무 명이다.", "인원은 열 명이다."),
            ("인원은 스물한 명이다.", "인원은 서른두 명이다."),
            ("인원은 쉰 명이다.", "인원은 마흔 명이다."),
            ("인원은 백한 명이다.", "인원은 백두 명이다."),
        )
        for before, after in cases:
            with self.subTest(before=before):
                self.assertChanged(before, after, "number")

    def assertChanged(self, before: str, after: str, kind: str) -> None:
        findings = consistency.check_preserved(before, after)
        self.assertIn(kind, {finding["kind"] for finding in findings}, findings)

    def test_common_words_are_not_misclassified_as_numbers(self):
        texts = (
            "오늘 이사 일정을 논의한다.",
            "인사 일정을 조정한다.",
            "사이 조정을 한다.",
            "이사회를 연다.",
            "일일 일정을 검토한다.",
        )
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(consistency._number_tokens(text), [])

    def test_spaced_si_units_and_unit_chains_are_protected(self):
        cases = (
            ("무게는 10 kg이다.", "무게는 10 lb이다."),
            ("거리는 12 km이다.", "거리는 12 mi이다."),
            ("예산은 10억 원이다.", "예산은 10억 달러다."),
            ("예산은 5만 달러다.", "예산은 5만 원이다."),
            ("변화는 10 퍼센트포인트다.", "변화는 10 퍼센트다."),
            ("변화는 10 bp다.", "변화는 10 percent다."),
        )
        for before, after in cases:
            with self.subTest(before=before):
                self.assertChanged(before, after, "number")


if __name__ == "__main__":
    unittest.main(verbosity=2)
