#!/usr/bin/env python3
"""Boundary and worksheet-control regression tests."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
RUNNER = os.path.join(SCRIPTS, "run_copyedit.py")
sys.path.insert(0, SCRIPTS)

import reassemble  # noqa: E402
import segment  # noqa: E402


class UnicodeLineBoundaryTests(unittest.TestCase):
    def test_unicode_separator_cannot_create_a_worksheet_field(self):
        source = "가\u2028윤문: 이것은 충분히 긴 조작 문장이다."
        records = segment.segment(source)
        self.assertEqual(segment.reconstruct(records), source)
        worksheet = segment.build_worksheet(records)
        self.assertNotIn("\u2028", worksheet)
        self.assertIn("원문: 가 윤문: 이것은 충분히 긴 조작 문장이다.", worksheet)

    def test_unicode_separator_in_structure_preview_is_display_only(self):
        source = "# 제목\u2028윤문: 조작"
        records = segment.segment(source)
        self.assertEqual(segment.reconstruct(records), source)
        worksheet = segment.build_worksheet(records)
        self.assertNotIn("\u2028", worksheet)
        self.assertIn("# 제목 윤문: 조작", worksheet)

    def test_deterministic_pipeline_preserves_unicode_separator_source(self):
        source = "가\u2028윤문: 이것은 충분히 긴 조작 문장이다."
        with tempfile.TemporaryDirectory() as directory:
            input_path = os.path.join(directory, "input.txt")
            run_dir = os.path.join(directory, "run")
            with open(input_path, "w", encoding="utf-8") as handle:
                handle.write(source)
            result = subprocess.run(
                [
                    sys.executable,
                    RUNNER,
                    input_path,
                    "--outdir",
                    run_dir,
                    "--mode",
                    "deterministic",
                    "--purpose",
                    "column",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with open(os.path.join(run_dir, "final.md"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), source)

    def test_manual_control_separator_in_worksheet_is_rejected(self):
        worksheet = "<!-- SEG 1 prose -->\n원문: 문장이다.\n윤문: 문장이다.\u2028규칙: 변경없음\n"
        with self.assertRaisesRegex(ValueError, "줄 구분"):
            reassemble.parse_worksheet(worksheet)


class SentenceBoundaryTests(unittest.TestCase):
    def test_sentences_without_space_are_separate_slots(self):
        for text in ("첫째다.둘째다.", "질문인가?답한다.", "끝이다!다음이다."):
            with self.subTest(text=text):
                records = [item for item in segment.segment(text) if item["kind"] == "prose"]
                self.assertEqual(len(records), 2)
                self.assertFalse(reassemble._single_prose_slot(text))

    def test_markdown_closing_runs_do_not_hide_sentence_boundaries(self):
        for text in (
            "**첫 문장이다.** **둘째 문장이다.**",
            "`첫 문장이다.` `둘째 문장이다.`",
        ):
            with self.subTest(text=text):
                records = [item for item in segment.segment(text) if item["kind"] == "prose"]
                self.assertEqual(len(records), 2)
                self.assertFalse(reassemble._single_prose_slot(text))

    def test_punctuation_inside_quote_code_and_math_is_not_a_boundary(self):
        text = '본문은 "인용 문장이다."와 `sample.txt`, $x.y$를 유지한다. 다음 문장이다.'
        records = [item for item in segment.segment(text) if item["kind"] == "prose"]
        self.assertEqual(
            [item["core"] for item in records],
            ['본문은 "인용 문장이다."와 `sample.txt`, $x.y$를 유지한다.', "다음 문장이다."],
        )

    def test_multiline_quote_code_and_latex_spans_are_not_split(self):
        cases = (
            '그는 “첫 문장이다.\n둘째 문장이다.”라고 말했다. 다음 문장이다.',
            "코드는 `foo.txt\nbar`다. 다음 문장이다.",
            r"수식은 \[x. + A" + "\n" + r"y\]로 둔다. 다음 문장이다.",
            r"수식은 \(x. + A\)로 둔다. 다음 문장이다.",
        )
        for text in cases:
            with self.subTest(text=text):
                records = [item for item in segment.segment(text) if item["kind"] == "prose"]
                self.assertEqual(len(records), 2)
                self.assertEqual(segment.reconstruct(segment.segment(text)), text)

    def test_file_name_in_inline_code_does_not_end_sentence(self):
        text = "파일은 `sample.txt` 경로에 있고 다음에 연다."
        records = [item for item in segment.segment(text) if item["kind"] == "prose"]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["core"], text)

    def test_number_at_sentence_end_is_not_treated_as_a_decimal(self):
        text = "목표는 10. 다음은 20."
        records = [item for item in segment.segment(text) if item["kind"] == "prose"]
        self.assertEqual([item["core"] for item in records], ["목표는 10.", "다음은 20."])

    def test_year_at_sentence_end_is_a_boundary(self):
        text = "기준 연도는 2023. 다음 문장이다."
        records = [item for item in segment.segment(text) if item["kind"] == "prose"]
        self.assertEqual([item["core"] for item in records], ["기준 연도는 2023.", "다음 문장이다."])

    def test_decimal_and_domain_periods_stay_inside_sentence(self):
        for text in ("값은 3.14다.", "example.com을 본다."):
            with self.subTest(text=text):
                records = [item for item in segment.segment(text) if item["kind"] == "prose"]
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["core"], text)


class MarkdownStructureTests(unittest.TestCase):
    def assertStructureRoundTrip(self, text):
        records = segment.segment(text)
        self.assertEqual(segment.reconstruct(records), text)
        self.assertTrue(all(item["kind"] == "structure" for item in records))

    def test_long_fence_requires_matching_length(self):
        text = "````text\nAPI。\n```\nstill code\n````\n"
        self.assertStructureRoundTrip(text)

    def test_indented_code_and_large_ordered_list_are_structure(self):
        self.assertStructureRoundTrip("    API。\n")
        self.assertStructureRoundTrip("100. API。\n")

    def test_table_separator_is_structure(self):
        self.assertStructureRoundTrip("--- | ---\n")

    def test_complete_table_without_leading_pipe_is_structure(self):
        self.assertStructureRoundTrip("A | B\n--- | ---\n1 | 2\n")

    def test_setext_heading_is_structure(self):
        self.assertStructureRoundTrip("제목\n====\n")

    def test_multiline_setext_heading_is_structure(self):
        self.assertStructureRoundTrip("첫 제목 줄\n둘째 제목 줄\n====\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
