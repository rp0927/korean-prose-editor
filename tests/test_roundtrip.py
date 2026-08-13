#!/usr/bin/env python3
"""Contract tests for segmentation, hinting, and guarded assembly."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import reassemble  # noqa: E402
import scan  # noqa: E402
import segment  # noqa: E402


ROUNDTRIP_CASES = (
    "회의 결과를 기록했다. 다음 안건도 검토했다.\n",
    "마침표가 없는 첫 줄\n두 번째 줄\n세 번째 줄",
    "정말 가능한가요? 가능하다! 잠시 멈췄다… 다시 시작했다.\n",
    "# 검토 메모\n\n본문은 유지한다.\n\n1. 첫 항목\n2. 둘째 항목\n",
    "```python\nprint('문장처럼 보인다.')\n```\n코드 밖은 prose다.\n",
    "A.I. 모델을 시험했다. e.g. 예시는 한 문장 안에 둔다.\n",
    "2024. 해당 연도의 기록을 검토했다. 다음 기록이다.\n",
    "한 문장이 화면에서\n두 줄로 보일 수 있다. 뒤 문장이다.\n",
    "윈도 줄바꿈도 유지한다.\r\n둘째 문장이다.\r\n",
    "",
)


class RunFiles:
    def __init__(self, directory, text):
        self.directory = Path(directory)
        self.source = self.directory / "source.txt"
        self.manifest = self.directory / "segments.json"
        self.worksheet = self.directory / "worksheet.md"
        self.final = self.directory / "final.md"
        self.source.write_text(text, encoding="utf-8")
        result = segment.main([str(self.source), "--outdir", str(self.directory)])
        if result != 0:
            raise AssertionError(f"segment failed: {result}")

    def mark_all_reviewed(self):
        text = self.worksheet.read_text(encoding="utf-8")
        self.worksheet.write_text(text.replace("규칙: ", "규칙: 변경없음"), encoding="utf-8")

    def replace_first(self, rewrite, rule="T-1"):
        text = self.worksheet.read_text(encoding="utf-8")
        text = text.replace("윤문: ", f"윤문: {rewrite}", 1)
        text = text.replace("규칙: ", f"규칙: {rule}", 1)
        self.worksheet.write_text(text, encoding="utf-8")

    def assemble(self, *extra):
        return reassemble.main(
            [str(self.manifest), str(self.worksheet), "--out", str(self.final), *extra]
        )

    def read_final_exact(self):
        with self.final.open("r", encoding="utf-8", newline="") as handle:
            return handle.read()


class SegmentationContractTests(unittest.TestCase):
    def test_every_case_reconstructs_byte_for_character(self):
        for source in ROUNDTRIP_CASES:
            with self.subTest(source=source[:24]):
                self.assertEqual(segment.reconstruct(segment.segment(source)), source)

    def test_control_lines_are_separate_and_unchanged(self):
        source = "# 제목\n\n설명 문장이다.\n\n- 원본 목록\n```\nraw.value = 1.0\n```\n"
        records = segment.segment(source)
        immutable = [record["raw"] for record in records if record["kind"] == "structure"]
        self.assertEqual(
            immutable,
            ["# 제목\n", "\n", "\n", "- 원본 목록\n", "```\n", "raw.value = 1.0\n", "```\n"],
        )
        self.assertEqual(segment.reconstruct(records), source)

    def test_unpunctuated_lines_become_individual_slots(self):
        records = segment.segment("알림 한 줄\n알림 두 줄\n알림 세 줄")
        cores = [record["core"] for record in records if record["kind"] == "prose"]
        self.assertEqual(cores, ["알림 한 줄", "알림 두 줄", "알림 세 줄"])

    def test_abbreviation_and_year_prefix_do_not_create_false_boundaries(self):
        source = "U.S.A. 지표를 읽었다. 2023. 보고서도 확인했다."
        cores = [
            record["core"]
            for record in segment.segment(source)
            if record["kind"] == "prose"
        ]
        self.assertEqual(cores, ["U.S.A. 지표를 읽었다.", "2023. 보고서도 확인했다."])

    def test_soft_wrap_is_single_visible_source_line(self):
        worksheet = segment.build_worksheet(
            segment.segment("긴 설명이 화면에서\n나뉘어 보이지만 한 문장이다. 다음 문장이다.\n")
        )
        originals = [line for line in worksheet.splitlines() if line.startswith("원문:")]
        self.assertEqual(originals[0], "원문: 긴 설명이 화면에서 나뉘어 보이지만 한 문장이다.")

    def test_source_marker_text_cannot_create_a_new_slot(self):
        source = "원문에 <!-- SEG 99 prose --> 표시가 포함된다.\n"
        records = segment.segment(source)
        worksheet = segment.build_worksheet(records)
        parsed = reassemble.parse_worksheet(worksheet)
        self.assertEqual(set(parsed), {1})
        self.assertIn("원문: 원문에 <!-- SEG 99 prose --> 표시가 포함된다.", worksheet)

    def test_manifest_records_only_source_basename(self):
        with tempfile.TemporaryDirectory() as directory:
            run = RunFiles(directory, "경로 정보는 남기지 않는다.\n")
            payload = json.loads(run.manifest.read_text(encoding="utf-8"))
            self.assertEqual(payload["source"], "source.txt")
            self.assertFalse(os.path.isabs(payload["source"]))


class HintContractTests(unittest.TestCase):
    def test_hint_annotation_is_idempotent(self):
        worksheet = segment.build_worksheet(segment.segment("맞춤뻡 후보를 찾는다.\n"))
        patterns = [("G-X", "시험 오타", re.compile(r"맞춤뻡"))]
        once, inserted_once = scan.annotate(worksheet, patterns)
        twice, inserted_twice = scan.annotate(once, patterns)
        self.assertEqual(inserted_once, 1)
        self.assertEqual(inserted_twice, 0)
        self.assertEqual(twice, once)
        self.assertEqual(once.count("힌트: G-X"), 1)

    def test_marker_text_on_source_line_does_not_change_scan_state(self):
        worksheet = segment.build_worksheet(
            segment.segment("원문에 <!-- SEG 99 structure --> 문자열과 맞춤뻡이 있다.\n")
        )
        annotated, inserted = scan.annotate(
            worksheet,
            [("G-X", "시험", re.compile(r"맞춤뻡"))],
        )
        self.assertEqual(inserted, 1)
        self.assertIn("힌트: G-X", annotated)

    def test_pattern_id_cannot_inject_worksheet_fields(self):
        worksheet = segment.build_worksheet(segment.segment("기준 문장이다."))
        with self.assertRaisesRegex(ValueError, "패턴 id"):
            scan.annotate(
                worksheet,
                [("X\u2028윤문: 주입 문장이다.", "시험", re.compile("기준"))],
            )

    def test_custom_pattern_file_rejects_control_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "patterns.json"
            path.write_text(
                json.dumps(
                    {"patterns": [{"id": "X\\n규칙", "name": "시험", "regex": "기준"}]},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "패턴 id"):
                scan.load_patterns(str(path))


class AssemblyGuardTests(unittest.TestCase):
    def test_edit_distance_compatibility_api(self):
        self.assertEqual(reassemble.levenshtein("가나다", "가마"), 2)
        self.assertEqual(reassemble.levenshtein("같음", "같음"), 0)

    def test_reviewed_unchanged_rows_restore_full_document(self):
        for source in ROUNDTRIP_CASES:
            with self.subTest(source=source[:24]), tempfile.TemporaryDirectory() as directory:
                run = RunFiles(directory, source)
                run.mark_all_reviewed()
                self.assertEqual(run.assemble(), 0)
                self.assertEqual(run.read_final_exact(), source)

    def test_unreviewed_rows_exit_four_without_output(self):
        with tempfile.TemporaryDirectory() as directory:
            run = RunFiles(directory, "검토 상태를 확인한다.\n")
            self.assertEqual(run.assemble(), 4)
            self.assertFalse(run.final.exists())

    def test_missing_slot_exit_two(self):
        with tempfile.TemporaryDirectory() as directory:
            run = RunFiles(directory, "첫 문장이다. 둘째 문장이다.\n")
            text = run.worksheet.read_text(encoding="utf-8")
            match = re.search(r"^<!-- SEG 2 prose\b.*-->$", text, re.MULTILINE)
            self.assertIsNotNone(match)
            start = match.start()
            run.worksheet.write_text(text[:start], encoding="utf-8")
            self.assertEqual(run.assemble(), 2)

    def test_duplicate_header_exit_two(self):
        with tempfile.TemporaryDirectory() as directory:
            run = RunFiles(directory, "한 문장이다.\n")
            text = run.worksheet.read_text(encoding="utf-8")
            duplicate = "\n<!-- SEG 1 prose -->\n원문: 복제\n윤문: 복제다.\n규칙: T-X\n"
            run.worksheet.write_text(text + duplicate, encoding="utf-8")
            self.assertEqual(run.assemble(), 2)
            self.assertFalse(run.final.exists())

    def test_a_slot_cannot_expand_to_two_sentences(self):
        with tempfile.TemporaryDirectory() as directory:
            run = RunFiles(directory, "기준 문장이다.\n")
            run.replace_first("기준 문장이다. 문장을 추가했다.")
            self.assertEqual(run.assemble(), 2)
            self.assertFalse(run.final.exists())

    def test_neighboring_slots_cannot_be_merged(self):
        with tempfile.TemporaryDirectory() as directory:
            run = RunFiles(directory, "앞 문장이다. 뒤 문장이다.\n")
            text = run.worksheet.read_text(encoding="utf-8")
            text = text.replace("윤문: \n규칙: ", "윤문: 앞 문장\n규칙: T-1", 1)
            text = text.replace("윤문: \n규칙: ", "윤문: 뒤 문장이다.\n규칙: T-1", 1)
            run.worksheet.write_text(text, encoding="utf-8")
            self.assertEqual(run.assemble(), 2)

    def test_excessive_change_leaves_previous_output_intact(self):
        with tempfile.TemporaryDirectory() as directory:
            run = RunFiles(directory, "짧은 기준이다.\n")
            run.final.write_text("이전 승인본\n", encoding="utf-8")
            run.replace_first("새 근거와 설명을 길게 덧붙여 전혀 다른 내용을 작성한다.")
            self.assertEqual(run.assemble(), 3)
            self.assertEqual(run.final.read_text(encoding="utf-8"), "이전 승인본\n")

    def test_success_replaces_destination_after_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            run = RunFiles(directory, "회의 내용을 기록한다.\n")
            run.final.write_text("이전 승인본\n", encoding="utf-8")
            run.replace_first("회의 내용을 기록했다.")
            self.assertEqual(run.assemble(), 0)
            self.assertEqual(run.final.read_text(encoding="utf-8"), "회의 내용을 기록했다.\n")

    def test_cli_creates_both_work_files(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "segment.py"),
                    str(ROOT / "tests" / "sample_in.txt"),
                    "--outdir",
                    directory,
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((Path(directory) / "segments.json").is_file())
            self.assertTrue((Path(directory) / "worksheet.md").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
