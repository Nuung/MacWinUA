"""Check that the version number is written only in `pyproject.toml` and that the package reports that value."""

import ast
import re

import macwinua
from tests._support import ROOT, load_pyproject, pyproject_value

# The shape of a version: two or more numbers joined by dots. It also matches a pre-release suffix such as `rc1` at the end.
VERSION_SHAPED = re.compile(r"\d+(\.\d+)+([a-z]+\d*)*")


def test_r016_package_has_no_version_literal() -> None:
    """R-016: The package code has no version-shaped string.

    The version is written only in `pyproject.toml`, and the package reads it from the installed package metadata.
    """
    violations: list[str] = []
    for path in sorted((ROOT / "macwinua").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and VERSION_SHAPED.fullmatch(node.value.strip()):
                violations.append(f"{path.relative_to(ROOT)}:{node.lineno}: {node.value!r}")

    assert not violations, "the package has version-shaped strings:\n" + "\n".join(violations)


def test_r016_version_matches_pyproject() -> None:
    """R-016: The `__version__` the package reports is the version written in `pyproject.toml`."""
    declared = pyproject_value(load_pyproject(), "project", "version")

    assert macwinua.__version__ == declared, (
        f"__version__ differs from the pyproject.toml version {declared!r}: {macwinua.__version__!r}"
    )
