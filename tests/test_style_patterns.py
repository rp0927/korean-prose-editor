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


class TestFluentPatterns(unittest.TestCase):
    """전보문체 복원 패턴(v2.1, fluent-korean 파생)의 정탐·오탐 양방향 검증."""

    def setUp(self):
        self.patterns = core.load_registry(REGISTRY)

    def _ids(self, lines):
        return [f["id"] for f in core.scan_lines(lines, self.patterns)]

    def test_connective_ending_detected(self):
        self.assertIn("connective-ending", self._ids(["로그를 확인하고."]))
        self.assertIn("connective-ending", self._ids(["원인은 지연이며."]))

    def test_connective_ending_skips_lists_and_complete_sentences(self):
        self.assertNotIn("connective-ending", self._ids(["- 로그를 확인하고."]))
        self.assertNotIn("connective-ending", self._ids(["로그를 확인하고 원인을 기록합니다."]))

    def test_nounphrase_ending_detected(self):
        self.assertIn("nounphrase-ending", self._ids(["설정 변경 후 재시작 필요."]))
        self.assertIn("nounphrase-ending", self._ids(["1차 검증 완료"]))

    def test_nounphrase_ending_skips_bullets_and_frontmatter(self):
        self.assertNotIn("nounphrase-ending", self._ids(["- 설정 변경 후 재시작 필요."]))
        self.assertNotIn("nounphrase-ending", self._ids(["ㅇ 기술적 보안대책을 수립해야 함"]))
        self.assertNotIn("nounphrase-ending", self._ids(["subtitle: 경영진 보고용 요약 포함"]))
        self.assertNotIn("nounphrase-ending", self._ids(["설정을 변경한 뒤에는 재시작해야 합니다."]))

    def test_genitive_chain_detected(self):
        self.assertIn("genitive-chain", self._ids(["사본의 문구의 상태의 확인이 필요하다."]))

    def test_genitive_chain_allows_ordinal(self):
        self.assertNotIn("genitive-chain", self._ids(["여러분의 제2의 뇌의 구조는 단순하다."]))
        self.assertNotIn("genitive-chain", self._ids(["사본에 기재된 문구가 어떤 상태인지 확인해야 한다."]))

    def test_emdash_cluster_detected(self):
        self.assertIn("emdash-cluster", self._ids(["세 가지 원인 — 지연, 누락, 중복 — 을 정리했다."]))

    def test_emdash_single_and_table_allowed(self):
        self.assertNotIn("emdash-cluster", self._ids(["이 방식은 단순하다 — 폴더 안의 파일 뭉치다."]))
        self.assertNotIn("emdash-cluster", self._ids(["| 셀 — 값 | 셀 — 값 |"]))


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
