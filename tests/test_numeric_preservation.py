#!/usr/bin/env python3
"""Regression tests for complete numeric-expression preservation."""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import verify_consistency as consistency  # noqa: E402


class NumericExpressionTests(unittest.TestCase):
    def assertNumberChange(self, before: str, after: str) -> None:
        findings = consistency.check_preserved(before, after)
        self.assertIn("number", {item["kind"] for item in findings}, findings)

    def test_korean_number_magnitude_change_is_detected(self):
        self.assertNumberChange("예산은 삼천만 원이다.", "예산은 삼백만 원이다.")

    def test_relation_operator_changes_are_detected(self):
        cases = (
            ("찬성은 3/4이다.", "찬성은 3-4이다."),
            ("비율은 1:2이다.", "비율은 1+2이다."),
            ("증가율은 3–5%다.", "증가율은 3+5%다."),
        )
        for before, after in cases:
            with self.subTest(before=before, after=after):
                self.assertNumberChange(before, after)

    def test_date_separator_change_is_detected(self):
        self.assertNumberChange(
            "기준일은 2026-08-13이다.",
            "기준일은 2026/08/13이다.",
        )

    def test_korean_sign_change_is_detected(self):
        self.assertNumberChange("기온은 영하 삼 도다.", "기온은 영상 삼 도다.")

    def test_equivalent_spacing_fullwidth_and_dash_forms_are_allowed(self):
        cases = (
            ("질량은 10kg이다.", "질량은 １０kg이다!"),
            ("가격은 $10이다.", "가격은 ＄ １０이다!"),
            ("범위는 3–5%다.", "범위는 ３-５ %다!"),
        )
        for before, after in cases:
            with self.subTest(before=before, after=after):
                self.assertEqual(consistency.check_preserved(before, after), [])

    def test_complete_expression_count_and_order_are_checked(self):
        count_findings = consistency.check_preserved(
            "비율은 1:2이고 다시 1:2이다.",
            "비율은 1:2이다.",
        )
        self.assertTrue(
            any(
                item["kind"] == "number"
                and item.get("token") == "1:2"
                and item.get("before_count") == 2
                and item.get("after_count") == 1
                for item in count_findings
            ),
            count_findings,
        )

        order_findings = consistency.check_preserved(
            "먼저 1:2이고 다음은 3/4이다.",
            "먼저 3/4이고 다음은 1:2이다.",
        )
        self.assertIn("number-order", {item["kind"] for item in order_findings})

    def test_quote_and_latex_changes_stay_protected_with_numeric_change(self):
        findings = consistency.check_preserved(
            '그는 "목표 3/4"라고 쓰고 식은 $x+y$이며 비율은 1:2라 했다.',
            '그는 "목표 3-4"라고 쓰고 식은 $x-y$이며 비율은 1+2라 했다.',
        )
        kinds = {item["kind"] for item in findings}
        self.assertTrue({"number", "quotation", "math"}.issubset(kinds), findings)


if __name__ == "__main__":
    unittest.main(verbosity=2)
