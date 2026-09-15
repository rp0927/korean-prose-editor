#!/usr/bin/env python3
"""Validate that korean-prose-editor is ready to package publicly.

The validator is intentionally dependency-free. It checks the source tree that
would be distributed and ignores local run output and Python bytecode caches.

Exit codes:
  0  all checks passed
  1  release-readiness findings were detected
  2  invalid input or an unexpected validator error
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Pattern, Sequence, Tuple


REQUIRED_DOCUMENTS: Tuple[str, ...] = (
    "README.md",
    "LICENSE",
    "NOTICE",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "SKILL.md",
    ".grok-plugin/plugin.json",
    "commands/copyedit.md",
    "agents/copyedit.md",
    "release-files.txt",
)

# These directories are runtime state or tool caches, not release inputs.
EXCLUDED_DIRECTORIES = frozenset(
    {
        "_workspace",
        "_archives",
        "local-runs",
        "release-artifacts",
        ".previous-finish",
        "__pycache__",
        ".git",
        ".mypy_cache",
        ".pytest_cache",
    }
)

SECRET_PATTERNS: Tuple[Tuple[str, Pattern[str]], ...] = (
    ("private-key", re.compile(r"BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY")),
    (
        "assigned-secret",
        re.compile(
            r"(?i)(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)"
            r"\s*[:=]\s*['\"]?[A-Za-z0-9_./+=-]{12,}"
        ),
    ),
)

ATTRIBUTION_FILES = frozenset(
    {
        "README.md",
        "NOTICE",
        "docs/cross-review-brief.md",
    }
)


def _literal(*parts: str) -> str:
    """Build a sensitive marker without reproducing it in this source file."""
    return "".join(parts)


def _contains_word(value: str) -> Pattern[str]:
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(value) + r"(?![A-Za-z0-9_])", re.IGNORECASE)


INTERNAL_PATTERNS: Tuple[Tuple[str, Pattern[str]], ...] = (
    ("absolute-user-path", re.compile(re.escape(_literal("/", "Users", "/")), re.IGNORECASE)),
    ("personal-worktree", re.compile(re.escape(_literal(".", "grok", "/", "worktrees")), re.IGNORECASE)),
    ("workspace-name", re.compile(re.escape(_literal("42", "workspace")), re.IGNORECASE)),
    ("company-name", re.compile(re.escape(_literal("42", "maru")), re.IGNORECASE)),
    ("cloud-cli", _contains_word(_literal("G", "WS"))),
    ("private-corpus", re.compile(re.escape(_literal("Big", "Kinds")), re.IGNORECASE)),
    ("private-skill", re.compile(re.escape(_literal("ai", "-", "weekly")), re.IGNORECASE)),
    ("private-persona", re.compile(re.escape(_literal("round", "table")), re.IGNORECASE)),
    ("private-data-root", _contains_word(_literal("PROJECT", "_", "2026"))),
    ("private-notes-root", _contains_word(_literal("MEETING", "_", "NOTES", "_", "DIR"))),
    (
        "private-archive",
        re.compile(re.escape(_literal("Korean", "-", "Prose", "-", "Editor", "-", "Archive")), re.IGNORECASE),
    ),
)

UPSTREAM_IDENTIFIERS: Tuple[Tuple[str, Pattern[str]], ...] = (
    (
        "upstream-owner",
        re.compile(re.escape(_literal("Turtle", "-", "Hwan")), re.IGNORECASE),
    ),
    (
        "upstream-project",
        re.compile(re.escape(_literal("im", "-", "ai", "-", "copyeditor")), re.IGNORECASE),
    ),
)


class ReleaseInputError(ValueError):
    """Raised when the requested package root cannot be validated."""


@dataclass(frozen=True)
class Finding:
    code: str
    path: str
    message: str
    line: Optional[int] = None

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class ValidationReport:
    root: str
    files_checked: int
    json_files_checked: int
    shell_files_checked: int
    findings: Tuple[Finding, ...]
    notes: Tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.findings

    def to_dict(self) -> Dict[str, object]:
        return {
            "ok": self.ok,
            "root": self.root,
            "files_checked": self.files_checked,
            "json_files_checked": self.json_files_checked,
            "shell_files_checked": self.shell_files_checked,
            "findings": [finding.to_dict() for finding in self.findings],
            "notes": list(self.notes),
        }


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def iter_package_entries(root: Path) -> Iterator[Path]:
    """Yield release candidates without following directory symlinks."""
    for current, directory_names, file_names in os.walk(str(root), followlinks=False):
        current_path = Path(current)
        kept_directories: List[str] = []
        for name in sorted(directory_names):
            if name in EXCLUDED_DIRECTORIES:
                continue
            candidate = current_path / name
            if candidate.is_symlink():
                yield candidate
            else:
                kept_directories.append(name)
        directory_names[:] = kept_directories
        for name in sorted(file_names):
            # Linked worktrees store Git metadata in a file, not a directory.
            if name == ".git" and current_path == root:
                continue
            yield current_path / name


def _check_release_manifest(root: Path) -> List[Finding]:
    """Require the archive allowlist to include the plugin's public entrypoints."""
    manifest_path = root / "release-files.txt"
    if not manifest_path.is_file():
        return []  # Reported with the other required files.
    findings: List[Finding] = []
    included: List[str] = []
    for line, raw in enumerate(manifest_path.read_text(encoding="utf-8").splitlines(), 1):
        entry = raw
        if not entry:
            continue
        relative = Path(entry)
        if (
            entry != entry.strip()
            or entry.startswith(("-", "#"))
            or "\\" in entry
            or relative.is_absolute()
            or relative == Path(".")
            or ".." in relative.parts
            or any(part in EXCLUDED_DIRECTORIES for part in relative.parts)
        ):
            findings.append(Finding("release-manifest", "release-files.txt", "Unsafe archive entry: {}.".format(entry), line))
            continue
        candidate = root / relative
        if not candidate.exists():
            findings.append(Finding("release-manifest", "release-files.txt", "Archive entry does not exist: {}.".format(entry), line))
            continue
        included.append(relative.as_posix().rstrip("/"))
    for required in REQUIRED_DOCUMENTS:
        if not any(required == entry or required.startswith(entry + "/") for entry in included):
            findings.append(Finding("release-manifest", "release-files.txt", "Archive omits required file: {}.".format(required)))
    return findings


def _is_within(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath((str(path), str(root))) == str(root)
    except ValueError:
        return False


def _check_symlink(path: Path, root: Path, relative_path: str) -> List[Finding]:
    if not path.is_symlink():
        return []

    target_text = os.readlink(str(path))
    if os.path.isabs(target_text):
        return [
            Finding(
                "absolute-symlink",
                relative_path,
                "Symlink targets must be relative.",
            )
        ]

    try:
        resolved = path.resolve(strict=True)
    except (FileNotFoundError, RuntimeError, OSError):
        return [
            Finding(
                "broken-symlink",
                relative_path,
                "Symlink target does not resolve.",
            )
        ]

    root_resolved = root.resolve()
    if not _is_within(resolved, root_resolved):
        return [
            Finding(
                "escaping-symlink",
                relative_path,
                "Symlink target must remain inside the package root.",
            )
        ]
    relative_target = resolved.relative_to(root_resolved)
    if any(part in EXCLUDED_DIRECTORIES for part in relative_target.parts):
        return [
            Finding(
                "excluded-target-symlink",
                relative_path,
                "Symlink target must not point into excluded runtime state.",
            )
        ]
    return []


def _first_line(text: str, match: re.Match[str]) -> int:
    return text.count("\n", 0, match.start()) + 1


def _scan_text(text: str, relative_path: str) -> List[Finding]:
    findings: List[Finding] = []
    for marker_name, pattern in INTERNAL_PATTERNS:
        match = pattern.search(text)
        if match:
            findings.append(
                Finding(
                    "internal-reference",
                    relative_path,
                    "Internal marker detected: {}.".format(marker_name),
                    _first_line(text, match),
                )
            )

    if relative_path not in ATTRIBUTION_FILES:
        for marker_name, pattern in UPSTREAM_IDENTIFIERS:
            match = pattern.search(text)
            if match:
                findings.append(
                    Finding(
                        "attribution-scope",
                        relative_path,
                        "Upstream identifier is outside an approved attribution/review file: {}.".format(marker_name),
                        _first_line(text, match),
                    )
                )
    for marker_name, pattern in SECRET_PATTERNS:
        match = pattern.search(text)
        if match:
            findings.append(
                Finding(
                    "secret-pattern",
                    relative_path,
                    "Possible secret detected: {}.".format(marker_name),
                    _first_line(text, match),
                )
            )
    return findings


def _read_utf8(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def _check_json(path: Path, relative_path: str) -> Optional[Finding]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            json.load(handle)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        return Finding(
            "invalid-json",
            relative_path,
            "JSON parsing failed: {}.".format(str(exc).splitlines()[0]),
        )
    return None


def _check_shell(path: Path, relative_path: str, bash_path: str) -> Optional[Finding]:
    try:
        result = subprocess.run(
            [bash_path, "-n", "--", str(path)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Finding("shell-check-error", relative_path, "Shell syntax check failed to run: {}.".format(exc))

    if result.returncode == 0:
        return None
    detail = (result.stderr or result.stdout or "syntax error").strip().splitlines()[0]
    return Finding("invalid-shell", relative_path, "Shell syntax check failed: {}.".format(detail))


def validate_release(root: Path, check_shell: bool = True) -> ValidationReport:
    """Run release checks against ``root`` and return a structured report."""
    root = Path(root).expanduser().absolute()
    if not root.exists():
        raise ReleaseInputError("Package root does not exist: {}".format(root))
    if not root.is_dir():
        raise ReleaseInputError("Package root is not a directory: {}".format(root))

    findings: List[Finding] = []
    notes: List[str] = []
    present_runtime = sorted(
        name for name in EXCLUDED_DIRECTORIES if (root / name).exists()
    )
    if present_runtime:
        notes.append(
            "Excluded runtime/cache directories are present and must not be copied "
            "outside the manifest-based archive: " + ", ".join(present_runtime)
        )
    for document in REQUIRED_DOCUMENTS:
        document_path = root / document
        if not document_path.exists() or not document_path.is_file():
            findings.append(
                Finding("required-document", document, "Required public document is missing.")
            )

    findings.extend(_check_release_manifest(root))

    bash_path = shutil.which("bash") if check_shell else None
    if check_shell and not bash_path:
        notes.append("bash was not found; shell syntax checks were skipped.")

    entries = list(iter_package_entries(root))
    json_count = 0
    shell_count = 0
    for path in entries:
        relative_path = _relative(path, root)
        findings.extend(_check_symlink(path, root, relative_path))

        # The relative path itself can reveal an internal source even when a
        # binary file cannot be decoded as UTF-8.
        findings.extend(_scan_text(relative_path, relative_path))

        if path.is_symlink() or not path.is_file():
            continue

        if path.suffix.lower() == ".json":
            json_count += 1
            json_finding = _check_json(path, relative_path)
            if json_finding:
                findings.append(json_finding)

        text = _read_utf8(path)
        if text is not None:
            findings.extend(_scan_text(text, relative_path))

        if bash_path and path.suffix.lower() == ".sh":
            shell_count += 1
            shell_finding = _check_shell(path, relative_path, bash_path)
            if shell_finding:
                findings.append(shell_finding)

    findings.sort(key=lambda item: (item.path, item.line or 0, item.code, item.message))
    return ValidationReport(
        root=str(root),
        files_checked=len(entries),
        json_files_checked=json_count,
        shell_files_checked=shell_count,
        findings=tuple(findings),
        notes=tuple(notes),
    )


def _print_human(report: ValidationReport) -> None:
    status = "PASS" if report.ok else "FAIL"
    print(
        "{}: {} files, {} JSON files, {} shell files, {} findings".format(
            status,
            report.files_checked,
            report.json_files_checked,
            report.shell_files_checked,
            len(report.findings),
        )
    )
    for finding in report.findings:
        location = finding.path
        if finding.line is not None:
            location = "{}:{}".format(location, finding.line)
        print("[{}] {} — {}".format(finding.code, location, finding.message))
    for note in report.notes:
        print("NOTE: {}".format(note))


def _default_root() -> Path:
    return Path(__file__).absolute().parent.parent


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the public release contents.")
    parser.add_argument("root", nargs="?", default=str(_default_root()), help="Package root to validate")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print a machine-readable report")
    parser.add_argument("--skip-shell", action="store_true", help="Skip bash syntax checks")
    args = parser.parse_args(argv)

    try:
        report = validate_release(Path(args.root), check_shell=not args.skip_shell)
    except (ReleaseInputError, OSError) as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc), "exit_code": 2}, ensure_ascii=False, indent=2))
        else:
            print("ERROR: {}".format(exc), file=sys.stderr)
        return 2
    except Exception as exc:  # Defensive boundary for CI callers.
        if args.as_json:
            print(json.dumps({"ok": False, "error": "validator failure: {}".format(exc), "exit_code": 2}, ensure_ascii=False, indent=2))
        else:
            print("ERROR: validator failure: {}".format(exc), file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True))
    else:
        _print_human(report)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
