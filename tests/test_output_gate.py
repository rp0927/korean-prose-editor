#!/usr/bin/env python3
"""Standalone boundary tests for the public prose gate."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "gate_korean_prose.sh"


class TestStandaloneOutputGate(unittest.TestCase):
    def _run(self, text: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.md"
            path.write_text(text, encoding="utf-8")
            return subprocess.run(
                ["/bin/bash", str(GATE), str(path)],
                capture_output=True,
                text=True,
            )

    def test_clean_prose_passes(self):
        result = self._run("요구사항을 문서에 기록한다.\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_hard_pattern_fails(self):
        banned = "박" + "는다"
        result = self._run(f"설정값을 코드에 {banned}.\n")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)

    def test_missing_input_is_usage_error(self):
        missing = os.path.join(tempfile.gettempdir(), "kpe-definitely-missing.md")
        result = subprocess.run(
            ["/bin/bash", str(GATE), missing],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
