#!/usr/bin/env python3
"""문체 패턴 레지스트리와 CLI 계약을 검증한다."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
REGISTRY = os.path.join(ROOT, "references", "style-pattern-registry.json")
sys.path.insert(0, SCRIPTS)

import style_lint_core as core  # noqa: E402


class TestRegistry(unittest.TestCase):
    def test_registry_has_unique_ids_and_valid_severity(self):
        with open(REGISTRY, encoding="utf-8") as f:
            data = json.load(f)
        patterns = data["patterns"]
        ids = [p["id"] for p in patterns]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(patterns)
        self.assertTrue(all(p["severity"] in {"HARD", "SOFT", "MONITOR"} for p in patterns))

    def test_hard_bad_example_detected(self):
        patterns = core.load_registry(REGISTRY)
        findings = core.scan_lines(["계약서에 면책 조항을 박는다."], patterns)
        self.assertEqual([f["severity"] for f in findings], ["HARD"])

    def test_literal_physical_use_is_allowed(self):
        """물리적 동작을 정확하게 가리키는 용례는 HARD 오탐에서 제외한다."""
        patterns = core.load_registry(REGISTRY)
        for sentence in (
            "벽에 못을 박는다.",
            "못을 벽에 박는다.",
            "말뚝을 땅에 깊이 박는다.",
            "나사를 단단히 박는다.",
            "송곳을 판자에 박는다.",
        ):
            with self.subTest(sentence=sentence):
                findings = core.scan_lines([sentence], patterns)
                self.assertFalse(findings)

    def test_abstract_ambiguous_uses_remain_hard(self):
        patterns = core.load_registry(REGISTRY)
        for sentence in (
            "계약서에 조항을 박는다.",
            "문서에 키워드를 박아둔다.",
            "결정표에 호환성 축을 박는다.",
        ):
            with self.subTest(sentence=sentence):
                findings = core.scan_lines([sentence], patterns)
                self.assertEqual([f["severity"] for f in findings], ["HARD"])

    def test_backtick_and_tilde_fences_are_excluded_equally(self):
        patterns = core.load_registry(REGISTRY)
        for marker in ("```", "~~~"):
            with self.subTest(marker=marker):
                lines = [
                    marker + "text",
                    "계약서에 면책 조항을 박는다.",
                    marker,
                    "문서에 키워드를 박아둔다.",
                ]
                findings = core.scan_lines(lines, patterns)
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0]["line"], 4)

    def test_other_fence_marker_does_not_close_active_fence(self):
        patterns = core.load_registry(REGISTRY)
        findings = core.scan_lines(
            [
                "~~~~",
                "계약서에 면책 조항을 박는다.",
                "```",
                "문서에 키워드를 박아둔다.",
                "~~~~",
                "결정표에 호환성 축을 박는다.",
            ],
            patterns,
        )
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["line"], 6)


class TestCLI(unittest.TestCase):
    def _run(self, text, *args):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sample.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "detect_style_patterns.py"), path, *args],
                capture_output=True,
                text=True,
            )

    def test_clean_exit_zero(self):
        result = self._run("계약서에 면책 조항을 명시한다.\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_literal_physical_use_exit_zero(self):
        for sentence in ("벽에 못을 박는다.", "못을 벽에 박는다.", "송곳을 판자에 박는다."):
            with self.subTest(sentence=sentence):
                result = self._run(sentence + "\n")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_hard_exit_one(self):
        result = self._run("계약서에 면책 조항을 박는다.\n")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)

    def test_json_contract(self):
        result = self._run("처리가 됩니다.\n", "--json")
        payload = json.loads(result.stdout)
        self.assertIn("counts", payload)
        self.assertIn("findings", payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
