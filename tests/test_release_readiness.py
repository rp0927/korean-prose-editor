#!/usr/bin/env python3
"""Unit tests for the standalone public-release validator."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).absolute().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import validate_release as release  # noqa: E402


OWNER_ID = "".join(("Turtle", "-", "Hwan"))
PROJECT_ID = "".join(("im", "-", "ai", "-", "copyeditor"))


class ReleaseTreeMixin:
    def make_valid_tree(self, parent: str) -> Path:
        root = Path(parent) / "package"
        root.mkdir()
        public_text = "Inspired by {}/{}.\n".format(OWNER_ID, PROJECT_ID)
        documents = {
            "README.md": "# Example\n\n" + public_text,
            "LICENSE": "MIT License\n",
            "NOTICE": public_text,
            "SECURITY.md": "# Security\n\nReport vulnerabilities privately.\n",
            "CONTRIBUTING.md": "# Contributing\n\nRun the tests before submitting a change.\n",
            "SKILL.md": "---\nname: korean-prose-editor\ndescription: Edit Korean prose.\n---\n",
            ".grok-plugin/plugin.json": json.dumps({"name": "korean-prose-editor", "version": "1.0.1", "skills": ["."]}),
            "commands/copyedit.md": "Read SKILL.md.\n",
            "agents/copyedit.md": "Read SKILL.md.\n",
            "release-files.txt": "\n".join(release.REQUIRED_DOCUMENTS) + "\nreferences\nscripts\n",
        }
        for name, content in documents.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(content, encoding="utf-8")
        (root / "references").mkdir()
        (root / "references" / "config.json").write_text(
            json.dumps({"version": 1}), encoding="utf-8"
        )
        (root / "scripts").mkdir()
        (root / "scripts" / "check.sh").write_text(
            "#!/usr/bin/env bash\nexit 0\n", encoding="utf-8"
        )
        return root

    @staticmethod
    def codes(report: release.ValidationReport) -> set:
        return {finding.code for finding in report.findings}


class TestReleaseValidation(ReleaseTreeMixin, unittest.TestCase):
    def test_valid_tree_passes_and_reports_counts(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            report = release.validate_release(root, check_shell=False)
        self.assertTrue(report.ok, report.findings)
        self.assertEqual(report.json_files_checked, 2)
        self.assertEqual(report.shell_files_checked, 0)
        self.assertGreaterEqual(report.files_checked, 7)

    def test_missing_public_documents_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            (root / "SECURITY.md").unlink()
            (root / "NOTICE").unlink()
            report = release.validate_release(root, check_shell=False)
        missing = {finding.path for finding in report.findings if finding.code == "required-document"}
        self.assertEqual(missing, {"SECURITY.md", "NOTICE"})

    def test_every_release_json_is_parsed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            (root / "references" / "broken.json").write_text("{nope", encoding="utf-8")
            report = release.validate_release(root, check_shell=False)
        self.assertIn("invalid-json", self.codes(report))
        self.assertEqual(report.json_files_checked, 3)

    def test_internal_markers_are_rejected_in_paths_and_content(self):
        markers = (
            "/" + "Users" + "/someone/project",
            "." + "grok" + "/" + "worktrees" + "/private",
            "G" + "WS",
            "Big" + "Kinds",
            "ai" + "-" + "weekly",
            "round" + "table",
        )
        for marker in markers:
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as temp_dir:
                root = self.make_valid_tree(temp_dir)
                (root / "notes.txt").write_text("reference: {}\n".format(marker), encoding="utf-8")
                report = release.validate_release(root, check_shell=False)
                self.assertIn("internal-reference", self.codes(report))

    def test_upstream_identifiers_are_limited_to_attribution_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            docs = root / "docs"
            docs.mkdir()
            (docs / "cross-review-brief.md").write_text(
                "Compare {}/{} independently.\n".format(OWNER_ID, PROJECT_ID),
                encoding="utf-8",
            )
            (root / "PROCESS.md").write_text(
                "Copied from {}/{}.\n".format(OWNER_ID, PROJECT_ID), encoding="utf-8"
            )
            report = release.validate_release(root, check_shell=False)
        findings = [item for item in report.findings if item.code == "attribution-scope"]
        self.assertEqual({item.path for item in findings}, {"PROCESS.md"})
        self.assertEqual(len(findings), 2)

    def test_runtime_and_cache_directories_are_not_release_inputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            marker = "/" + "Users" + "/private"
            for directory in (
                "_workspace",
                "_archives",
                "local-runs",
                "release-artifacts",
                ".previous-finish",
                "__pycache__",
            ):
                excluded = root / directory
                excluded.mkdir()
                (excluded / "bad.json").write_text("{not-json", encoding="utf-8")
                (excluded / "trace.txt").write_text(marker, encoding="utf-8")
            report = release.validate_release(root, check_shell=False)
        self.assertTrue(report.ok, report.findings)
        self.assertEqual(report.json_files_checked, 2)
        self.assertTrue(any("runtime/cache" in note for note in report.notes))

    def test_worktree_git_file_is_metadata_but_public_paths_are_still_scanned(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            marker = "/" + "Users" + "/private/repo/.git/worktrees/task"
            (root / ".git").write_text("gitdir: " + marker + "\n", encoding="utf-8")
            report = release.validate_release(root, check_shell=False)
            self.assertTrue(report.ok, report.findings)
            self.assertNotIn(root / ".git", list(release.iter_package_entries(root)))
            (root / "README.md").write_text(marker, encoding="utf-8")
            report = release.validate_release(root, check_shell=False)
            self.assertIn("internal-reference", self.codes(report))

    def test_missing_plugin_entrypoints_fail(self):
        for name in (".grok-plugin/plugin.json", "SKILL.md", "commands/copyedit.md", "agents/copyedit.md", "release-files.txt"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp_dir:
                root = self.make_valid_tree(temp_dir)
                (root / name).unlink()
                report = release.validate_release(root, check_shell=False)
                self.assertIn(name, {f.path for f in report.findings if f.code == "required-document"})

    def test_archive_manifest_must_include_plugin_entrypoints(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            manifest = root / "release-files.txt"
            manifest.write_text(manifest.read_text().replace(".grok-plugin/plugin.json\n", ""), encoding="utf-8")
            report = release.validate_release(root, check_shell=False)
            self.assertTrue(any(f.code == "release-manifest" and "omits required file: .grok-plugin/plugin.json" in f.message for f in report.findings))

    def test_archive_manifest_allows_component_directories(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            manifest = root / "release-files.txt"
            content = manifest.read_text()
            for name in (".grok-plugin/plugin.json", "commands/copyedit.md", "agents/copyedit.md"):
                content = content.replace(name, name.split("/")[0])
            manifest.write_text(content, encoding="utf-8")
            self.assertTrue(release.validate_release(root, check_shell=False).ok)

    def test_archive_manifest_rejects_metadata_and_missing_paths(self):
        for entry in (".git", ".", "./", "./.", "../private", "/private", "--add-file=private", "missing", "# comment", " scripts "):
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as temp_dir:
                root = self.make_valid_tree(temp_dir)
                manifest = root / "release-files.txt"
                manifest.write_text(manifest.read_text() + entry + "\n", encoding="utf-8")
                self.assertIn("release-manifest", self.codes(release.validate_release(root, check_shell=False)))

    def test_absolute_and_broken_symlinks_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            os.symlink(str(root / "README.md"), str(root / "absolute-link"))
            os.symlink("missing.txt", str(root / "broken-link"))
            report = release.validate_release(root, check_shell=False)
        self.assertIn("absolute-symlink", self.codes(report))
        self.assertIn("broken-symlink", self.codes(report))

    def test_relative_internal_symlink_passes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            (root / "shared.txt").write_text("shared\n", encoding="utf-8")
            os.symlink("shared.txt", str(root / "shared-link"))
            report = release.validate_release(root, check_shell=False)
        self.assertTrue(report.ok, report.findings)

    def test_symlink_into_runtime_state_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            runtime = root / "_workspace"
            runtime.mkdir()
            (runtime / "source.txt").write_text("private draft\n", encoding="utf-8")
            os.symlink("_workspace/source.txt", str(root / "published-source"))
            report = release.validate_release(root, check_shell=False)
        self.assertIn("excluded-target-symlink", self.codes(report))

    def test_private_key_and_assigned_secret_fail(self):
        samples = (
            "-----BEGIN " + "PRIVATE KEY-----\nexample\n",
            "api" + "_key = 'abcdefghijklmnop'\n",
        )
        for sample in samples:
            with self.subTest(sample=sample), tempfile.TemporaryDirectory() as temp_dir:
                root = self.make_valid_tree(temp_dir)
                (root / "secret.txt").write_text(sample, encoding="utf-8")
                report = release.validate_release(root, check_shell=False)
                self.assertIn("secret-pattern", self.codes(report))

    @unittest.skipUnless(shutil.which("bash"), "bash is required for this check")
    def test_invalid_shell_syntax_fails_when_bash_is_available(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            (root / "scripts" / "broken.sh").write_text("if true; then\n", encoding="utf-8")
            report = release.validate_release(root, check_shell=True)
        self.assertIn("invalid-shell", self.codes(report))
        self.assertEqual(report.shell_files_checked, 2)


@unittest.skipUnless(shutil.which("bash") and shutil.which("tar"), "bash and tar are required")
class TestReleaseArchive(ReleaseTreeMixin, unittest.TestCase):
    def make_archive_tree(self, parent: str) -> Path:
        root = self.make_valid_tree(parent)
        for name in ("validate_release.py", "archive_learning_data.sh"):
            shutil.copy2(SCRIPTS / name, root / "scripts" / name)
        tests = root / "tests"
        tests.mkdir()
        (tests / "test_smoke.py").write_text(
            "import unittest\nclass Smoke(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
            encoding="utf-8",
        )
        manifest = root / "release-files.txt"
        manifest.write_text(manifest.read_text() + "tests\n", encoding="utf-8")
        return root

    def test_archive_rejects_root_alias_before_writing_package(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_archive_tree(temp_dir)
            manifest = root / "release-files.txt"
            manifest.write_text(manifest.read_text() + "./\n", encoding="utf-8")
            output = Path(temp_dir) / "output"
            result = subprocess.run(
                ["bash", str(root / "scripts/archive_learning_data.sh"), "--output", str(output)],
                capture_output=True, text=True, timeout=30,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("release-manifest", result.stdout)
            self.assertEqual(list(output.glob("*.tar.gz")), [])

    def test_archive_excludes_all_validator_runtime_directories(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_archive_tree(temp_dir)
            marker = "/" + "Users" + "/private/input"
            for name in release.EXCLUDED_DIRECTORIES:
                excluded = root / "scripts" / name
                excluded.mkdir()
                (excluded / "private.txt").write_text(marker, encoding="utf-8")
            (root / ".git").write_text("gitdir: " + marker, encoding="utf-8")
            output = Path(temp_dir) / "output"
            result = subprocess.run(
                ["bash", str(root / "scripts/archive_learning_data.sh"), "--output", str(output)],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            archives = list(output.glob("*.tar.gz"))
            self.assertEqual(len(archives), 1)
            with tarfile.open(archives[0]) as archive:
                names = archive.getnames()
            for name in names:
                self.assertFalse(release.EXCLUDED_DIRECTORIES.intersection(Path(name).parts), name)
            self.assertIn("korean-prose-editor/.grok-plugin/plugin.json", names)
            self.assertIn("korean-prose-editor/commands/copyedit.md", names)
            self.assertIn("korean-prose-editor/agents/copyedit.md", names)


class TestReleaseCli(ReleaseTreeMixin, unittest.TestCase):
    def test_json_mode_and_success_exit_code(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = release.main([str(root), "--json", "--skip-shell"])
        payload = json.loads(output.getvalue())
        self.assertEqual(exit_code, 0)
        self.assertTrue(payload["ok"])

    def test_validation_failure_returns_one(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = self.make_valid_tree(temp_dir)
            (root / "LICENSE").unlink()
            with contextlib.redirect_stdout(io.StringIO()):
                exit_code = release.main([str(root), "--skip-shell"])
        self.assertEqual(exit_code, 1)

    def test_invalid_root_returns_two(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            missing = Path(temp_dir) / "does-not-exist"
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = release.main([str(missing), "--json"])
        payload = json.loads(output.getvalue())
        self.assertEqual(exit_code, 2)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["exit_code"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
