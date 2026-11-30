"""Check trailing whitespace, the final newline, and the size of repository files."""

import pathlib
import re
import shutil
import subprocess

import pytest

from tests._support import ROOT

MAX_BYTES = 500 * 1024
# Hangul syllables and compatibility jamo, written as escapes so this file stays free of them.
HANGUL_TEXT = re.compile(r"[\uac00-\ud7a3\u3131-\u318e]")


def listed_files() -> list[pathlib.Path]:
    """Return the files git tracks and the untracked files that are not ignored."""
    listing = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return [ROOT / name for name in listing.stdout.decode("utf-8").split("\0") if name]


def text_violations(text: str) -> list[str]:
    """Return the reasons for trailing whitespace and final newline violations."""
    reasons = [
        f"trailing whitespace on line {number}" for number, line in enumerate(text.splitlines(), start=1) if line != line.rstrip()
    ]
    if text and (not text.endswith("\n") or text.endswith(("\n\n", "\n\r\n"))):
        reasons.append("the file does not end with exactly one newline")
    return reasons


def test_tracked_files_pass_hygiene_checks() -> None:
    """Every file is at most 500 KB, and non-Python text files follow the whitespace rules."""
    if shutil.which("git") is None:
        pytest.skip("git is not available, so the file list cannot be read")
    if not (ROOT / ".git").exists():
        pytest.skip("this copy has no .git (for example a GitHub source archive), so the file list cannot be read")

    violations: list[str] = []
    for path in listed_files():
        # Skip symbolic links, because the file they point to is checked.
        # Also skip files that were deleted from the working tree but are still in the index.
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        data = path.read_bytes()
        if len(data) > MAX_BYTES:
            violations.append(f"{relative}: exceeds 500 KB ({len(data)} bytes)")
        # ruff checks whitespace and the final newline of Python files.
        if path.suffix == ".py":
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        violations.extend(f"{relative}: {reason}" for reason in text_violations(text))

    assert not violations, "hygiene violations:\n" + "\n".join(violations)


def test_text_files_contain_no_hangul() -> None:
    """The repository is written for a global audience, so no tracked or new text file contains Hangul.

    Code, tests, documents, workflows, the defect ledger and test data are all in English.
    """
    if shutil.which("git") is None:
        pytest.skip("no git command to list the files")
    if not (ROOT / ".git").exists():
        pytest.skip("this copy has no .git (for example a GitHub source archive), so the files cannot be listed")

    found: list[str] = []
    for path in listed_files():
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        found.extend(
            f"{path.relative_to(ROOT)}:{number}"
            for number, line in enumerate(text.splitlines(), start=1)
            if HANGUL_TEXT.search(line)
        )

    assert not found, f"Hangul in {len(found)} lines:\n" + "\n".join(found[:50])
