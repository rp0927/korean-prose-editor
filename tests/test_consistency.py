#!/usr/bin/env python3
"""Tests for ending, terminology, and source-token preservation checks."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
VERIFY = SCRIPTS / "verify_consistency.py"
sys.path.insert(0, str(SCRIPTS))

import verify_consistency as consistency  # noqa: E402


def write_text(directory, name, text):
    path = Path(directory) / name
    path.write_text(text, encoding="utf-8")
    return path


class EndingClassificationTests(unittest.TestCase):
    def test_four_classes(self):
        cases = {
            "자료를 전달했습니다.": "합니다체",
            "자료를 전달해요!": "해요체",
            "자료를 전달한다…": "한다체",
            "검토 자료": "기타",
        }
        for sentence, expected in cases.items():
            with self.subTest(sentence=sentence):
                self.assertEqual(consistency.ending_style(sentence), expected)

    def test_closing_marks_and_markdown_do_not_hide_ending(self):
        self.assertEqual(consistency.ending_style('"준비했습니다."'), "합니다체")
        self.assertEqual(consistency.ending_style("**확인해요**"), "해요체")


class EndingDriftTests(unittest.TestCase):
    def test_uniform_document_passes(self):
        report = consistency.check_endings(
            ["자료를 읽었다.", "근거를 확인했다.", "결론을 적었다."]
        )
        self.assertFalse(report["issue"])
        self.assertEqual(report["dominant"], "한다체")

    def test_minor_style_is_reported(self):
        report = consistency.check_endings(
            ["자료를 읽었다.", "근거를 확인했다.", "결론을 공유합니다."]
        )
        self.assertTrue(report["issue"])
        self.assertEqual(report["minority_total"], 1)

    def test_explicit_target_controls_comparison(self):
        report = consistency.check_endings(
            ["자료를 읽었다.", "결과를 공유합니다."], target="합니다체"
        )
        self.assertEqual(report["dominant"], "합니다체")
        self.assertEqual(report["minority_total"], 1)

    def test_only_new_baseline_deviation_fails(self):
        before = ["자료를 읽었다.", "결과를 공유했다.", "메모를 남겼다."]
        after = ["자료를 읽었다.", "결과를 공유합니다.", "메모를 남겼다."]
        report = consistency.check_endings(after, before)
        self.assertTrue(report["issue"])
        self.assertEqual(report["introduced"], [(2, "한다체", "합니다체")])

    def test_existing_mixture_is_not_an_edit_created_issue(self):
        before = ["자료를 읽었다.", "결과를 공유합니다."]
        after = ["근거를 읽었다.", "결론을 공유합니다."]
        report = consistency.check_endings(after, before)
        self.assertFalse(report["issue"])


class TerminologyTests(unittest.TestCase):
    def test_english_case_variants_are_found(self):
        report = consistency.check_terms("GitHub 문서와 github 링크를 함께 썼다.")
        self.assertTrue(report["issue"])
        self.assertEqual(report["english_total"], 1)

    def test_existing_english_variants_are_exempt_with_baseline(self):
        before = "GitHub와 github 표기가 이미 있었다."
        after = "GitHub와 github 표기를 그대로 뒀다."
        report = consistency.check_terms(after, before_text=before)
        self.assertFalse(report["issue"])

    def test_korean_variant_group_requires_two_present_forms(self):
        groups = [["라이선스", "라이센스"], ["메시지", "메세지"]]
        mixed = consistency.check_terms(
            "라이선스 본문과 라이센스 표가 있다.", variant_groups=groups
        )
        uniform = consistency.check_terms("메시지만 썼다.", variant_groups=groups)
        self.assertEqual(mixed["korean_total"], 1)
        self.assertFalse(uniform["issue"])

    def test_short_acronym_can_be_excluded_from_case_scan(self):
        report = consistency.check_terms("AI와 ai가 있다.", english_min_len=3)
        self.assertEqual(report["english_total"], 0)


class PreservationTests(unittest.TestCase):
    def assertKinds(self, findings, *expected):
        self.assertEqual({finding["kind"] for finding in findings}, set(expected))

    def test_spacing_and_sentence_punctuation_are_allowed(self):
        before = (
            '발표는 2025년 3월이다. API는 "준비 완료."라고 밝혔다. '
            "https://example.com/v1."
        )
        after = (
            "발표는 2025 년 3월이다! API는 “준비 완료”라고 밝혔다! "
            "https://example.com/v1!"
        )
        self.assertEqual(consistency.check_preserved(before, after), [])

    def test_year_change_is_detected(self):
        findings = consistency.check_preserved("기준 연도는 2025년이다.", "기준 연도는 2026년이다.")
        self.assertKinds(findings, "number")
        tokens = {finding["token"] for finding in findings}
        self.assertEqual(tokens, {"2025년", "2026년"})

    def test_amount_change_is_detected(self):
        findings = consistency.check_preserved("매출은 10억 원이다.", "매출은 11억 원이다.")
        self.assertKinds(findings, "number")
        self.assertEqual({item["token"] for item in findings}, {"10억", "11억"})

    def test_adjacent_latin_and_korean_unit_changes_are_detected(self):
        cases = (
            ("질량은 10kg이다.", "질량은 10g이다.", {"10KG", "10G"}),
            ("질량은 10킬로그램이다.", "질량은 10그램이다.", {"10킬로그램", "10그램"}),
            ("속도는 10km/h다.", "속도는 10m/s다.", {"10KM/H", "10M/S"}),
        )
        for before, after, expected_tokens in cases:
            with self.subTest(before=before):
                findings = consistency.check_preserved(before, after)
                number_tokens = {
                    item["token"] for item in findings if item["kind"] == "number"
                }
                self.assertEqual(number_tokens, expected_tokens)

    def test_currency_symbol_change_is_detected(self):
        findings = consistency.check_preserved("가격은 $10이다.", "가격은 €10이다.")
        number_tokens = {
            item["token"] for item in findings if item["kind"] == "number"
        }
        self.assertEqual(number_tokens, {"$10", "€10"})

    def test_number_scanner_does_not_absorb_arbitrary_korean_suffix(self):
        self.assertEqual(
            consistency.check_preserved("후보는 10가지다.", "후보는 10가지는 된다."),
            [],
        )

    def test_nfkc_latin_normalization_is_allowed(self):
        self.assertEqual(
            consistency.check_preserved("역할은 ＡＰＩ。", "역할은 API."),
            [],
        )

    def test_url_identifier_and_quote_changes_are_detected(self):
        cases = (
            (
                "문서는 https://example.com/a 에 있다.",
                "문서는 https://example.com/b 에 있다.",
                "url",
            ),
            ("OpenAI API를 사용한다.", "다른 도구를 사용한다.", "english"),
            ("Claude를 사용한다.", "도구를 사용한다.", "english"),
            ('담당자는 "검토 완료"라고 말했다.', '담당자는 "검토 중"이라고 말했다.', "quotation"),
            ("담당자는 '승인 완료'라고 말했다.", "담당자는 '승인 대기'라고 말했다.", "quotation"),
        )
        for before, after, expected_kind in cases:
            with self.subTest(kind=expected_kind):
                findings = consistency.check_preserved(before, after)
                self.assertIn(expected_kind, {item["kind"] for item in findings})

    def test_direct_quote_spacing_and_internal_punctuation_are_exact(self):
        cases = (
            ('그는 "아버지가 방에 있다"라고 말했다.', '그는 “아버지 가방에 있다”라고 말했다.'),
            ('그는 "지금, 멈춰"라고 말했다.', '그는 “지금 멈춰”라고 말했다.'),
            ('그는 "두  칸"이라고 말했다.', '그는 “두 칸”이라고 말했다.'),
            ('그는 "멈춰!"라고 말했다.', '그는 “멈춰”라고 말했다.'),
        )
        for before, after in cases:
            with self.subTest(after=after):
                findings = consistency.check_preserved(before, after)
                self.assertIn("quotation", {item["kind"] for item in findings})

    def test_quote_style_and_optional_final_period_are_allowed(self):
        cases = (
            ('담당자는 "그대로 유지한다."라고 말했다.', "담당자는 『그대로 유지한다』라고 말했다."),
            ("담당자는 「그대로 유지한다。」라고 말했다.", "담당자는 ‘그대로 유지한다’라고 말했다."),
        )
        for before, after in cases:
            with self.subTest(before=before):
                self.assertEqual(consistency.check_preserved(before, after), [])

    def test_dotted_abbreviation_and_plain_form_are_equivalent(self):
        self.assertEqual(
            consistency.check_preserved("A.I. 도구를 쓴다.", "AI 도구를 쓴다!"),
            [],
        )

    def test_duplicate_protected_token_count_is_checked(self):
        findings = consistency.check_preserved("API와 API를 쓴다.", "API를 쓴다.")
        matching = [item for item in findings if item["kind"] == "english" and item["token"] == "API"]
        self.assertEqual(matching[0]["before_count"], 2)
        self.assertEqual(matching[0]["after_count"], 1)

    def test_same_numeric_values_in_changed_order_are_detected(self):
        before = "2025년 매출은 10억이고 2026년 매출은 11억이다."
        after = "2025년 매출은 11억이고 2026년 매출은 10억이다."
        findings = consistency.check_preserved(before, after)
        order = [item for item in findings if item["kind"] == "number-order"]
        self.assertEqual(len(order), 1)
        self.assertEqual(order[0]["before"], ["2025년", "10억", "2026년", "11억"])
        self.assertEqual(order[0]["after"], ["2025년", "11억", "2026년", "10억"])

    def test_same_urls_in_changed_order_are_detected(self):
        before = "먼저 https://example.com/a 를 보고 다음 https://example.com/b 를 본다."
        after = "먼저 https://example.com/b 를 보고 다음 https://example.com/a 를 본다."
        findings = consistency.check_preserved(before, after)
        self.assertIn("url-order", {item["kind"] for item in findings})

    def test_inline_code_content_count_and_order_are_protected(self):
        cases = (
            ("명령은 `rm -rf data/`이다.", "명령은 `rm -rf /`이다.", "inline-code"),
            ("`alpha` 다음 `alpha`다.", "`alpha` 하나다.", "inline-code"),
            ("`alpha` 다음 `beta`다.", "`beta` 다음 `alpha`다.", "inline-code-order"),
            ("코드는 `foo A\nbar`다.", "코드는 `foo B\nbar`다.", "inline-code"),
        )
        for before, after, expected_kind in cases:
            with self.subTest(kind=expected_kind):
                findings = consistency.check_preserved(before, after)
                self.assertIn(expected_kind, {item["kind"] for item in findings})

    def test_math_content_count_and_order_are_protected(self):
        cases = (
            ("식은 $x+y$다.", "식은 $x-y$다.", "math"),
            ("식은 $$a+b$$다.", "식은 $$a-b$$다.", "math"),
            ("$x$ 다음 $x$다.", "$x$ 하나다.", "math"),
            ("$x$ 다음 $y$다.", "$y$ 다음 $x$다.", "math-order"),
            (r"식은 \(x+y\)다.", r"식은 \(x-y\)다.", "math"),
            (r"식은 \[a+b\]다.", r"식은 \[a-b\]다.", "math"),
        )
        for before, after, expected_kind in cases:
            with self.subTest(kind=expected_kind):
                findings = consistency.check_preserved(before, after)
                self.assertIn(expected_kind, {item["kind"] for item in findings})

    def test_multiline_and_escaped_quote_content_is_protected(self):
        cases = (
            ('그는 “첫 줄 역활\n둘째 줄”이라고 말했다.', '그는 “첫 줄 역할\n둘째 줄”이라고 말했다.'),
            ('그는 "바깥 \\"역활\\" 표기"라고 썼다.', '그는 "바깥 \\"역할\\" 표기"라고 썼다.'),
        )
        for before, after in cases:
            with self.subTest(before=before):
                self.assertIn(
                    "quotation",
                    {item["kind"] for item in consistency.check_preserved(before, after)},
                )

    def test_fenced_code_is_not_mistaken_for_inline_code_or_math(self):
        for marker in ("```", "~~~"):
            before = f"{marker}sh\n`old` $x+y$\n{marker}\n본문이다."
            after = f"{marker}sh\n`new` $x-y$\n{marker}\n본문이다."
            with self.subTest(marker=marker):
                findings = consistency.check_preserved(before, after)
                kinds = {item["kind"] for item in findings}
                self.assertNotIn("inline-code", kinds)
                self.assertNotIn("math", kinds)


class CommandLineTests(unittest.TestCase):
    def run_verify(self, *arguments):
        return subprocess.run(
            [sys.executable, str(VERIFY), *map(str, arguments)],
            capture_output=True,
            text=True,
        )

    def test_uniform_file_exits_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            final = write_text(directory, "final.md", "자료를 읽었다. 근거를 확인했다.\n")
            result = self.run_verify(final, "--no-english")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("판정: 일관됨", result.stdout)

    def test_mixed_endings_exit_one(self):
        with tempfile.TemporaryDirectory() as directory:
            final = write_text(directory, "final.md", "자료를 읽었다. 결과를 공유합니다.\n")
            result = self.run_verify(final)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("판정: 검토 필요", result.stdout)

    def test_warn_only_allows_style_issue(self):
        with tempfile.TemporaryDirectory() as directory:
            final = write_text(directory, "final.md", "자료를 읽었다. 결과를 공유합니다.\n")
            result = self.run_verify(final, "--warn-only")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_warn_only_does_not_allow_numeric_change(self):
        with tempfile.TemporaryDirectory() as directory:
            before = write_text(directory, "before.txt", "매출은 10억 원이다.\n")
            final = write_text(directory, "final.md", "매출은 11억 원이다.\n")
            result = self.run_verify(final, "--before", before, "--warn-only")
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("[실패] 보존 항목", result.stdout)

    def test_warn_only_does_not_allow_quote_code_or_math_change(self):
        cases = (
            ('그는 "아버지가 방"이라고 말했다.\n', '그는 “아버지 가방”이라고 말했다.\n'),
            ("명령은 `rm -rf data/`이다.\n", "명령은 `rm -rf /`이다.\n"),
            ("식은 $x+y$다.\n", "식은 $x-y$다.\n"),
        )
        for before_text, after_text in cases:
            with self.subTest(after=after_text):
                with tempfile.TemporaryDirectory() as directory:
                    before = write_text(directory, "before.txt", before_text)
                    final = write_text(directory, "final.md", after_text)
                    result = self.run_verify(final, "--before", before, "--warn-only")
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn("[실패] 보존 항목", result.stdout)

    def test_punctuation_only_change_exits_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            before = write_text(directory, "before.txt", "기준은 2025년이다.\n")
            final = write_text(directory, "final.md", "기준은 2025 년이다!\n")
            result = self.run_verify(final, "--before", before, "--warn-only")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_before_sentence_count_mismatch_exits_two(self):
        with tempfile.TemporaryDirectory() as directory:
            before = write_text(directory, "before.txt", "기준 문장이다.\n")
            final = write_text(directory, "final.md", "첫 문장이다. 둘째 문장이다.\n")
            result = self.run_verify(final, "--before", before)
            self.assertEqual(result.returncode, 2)
            self.assertIn("문장 수 불일치", result.stderr)

    def test_json_contains_preservation_findings(self):
        with tempfile.TemporaryDirectory() as directory:
            before = write_text(directory, "before.txt", "기준은 2025년이다.\n")
            final = write_text(directory, "final.md", "기준은 2026년이다.\n")
            result = self.run_verify(final, "--before", before, "--json")
            payload = json.loads(result.stdout)
            self.assertTrue(payload["issue"])
            self.assertTrue(payload["preserved"])

    def test_missing_input_exits_two(self):
        missing = Path(tempfile.gettempdir()) / "korean-prose-editor-no-such-file.md"
        result = self.run_verify(missing)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
