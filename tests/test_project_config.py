"""Check the declarations in the project configuration files."""

import re

import pytest

from tests._support import ROOT, load_pyproject, pyproject_value, python_classifier_minors


def test_pyproject_uses_only_pep621_and_pep735_tables() -> None:
    """Use only the standard tables, with no Poetry-specific table."""
    pyproject = load_pyproject()

    assert "poetry" not in pyproject.get("tool", {}), "[tool.poetry] table is still present"
    assert "project" in pyproject, "PEP 621 [project] table is missing"
    assert "dependency-groups" in pyproject, "PEP 735 [dependency-groups] table is missing"


@pytest.mark.parametrize("name", ["poetry.lock", ".pre-commit-config.yaml"])
def test_retired_tooling_files_are_absent(name: str) -> None:
    """Files of retired tools are not left in the repository."""
    assert not (ROOT / name).exists(), f"retired tool file is still present: {name}"


def test_build_backend_is_uv_build_with_upper_bound() -> None:
    """The build backend is uv_build alone, with an upper bound."""
    pyproject = load_pyproject()

    assert pyproject_value(pyproject, "build-system", "build-backend") == "uv_build", "build backend is not uv_build"
    requires = pyproject_value(pyproject, "build-system", "requires")
    assert len(requires) == 1, f"expected exactly one build requirement: {requires}"
    # The upper bound is accepted with any number of parts (<1, <0.14, <1.0.0), and a missing part counts as 0.
    bounds = re.fullmatch(r"uv_build>=(\d+)\.(\d+)\.(\d+),<(\d+)(?:\.(\d+))?(?:\.(\d+))?", requires[0])
    assert bounds is not None, f"not a uv_build lower and upper bound: {requires[0]}"
    lower = tuple(int(part) for part in bounds.group(1, 2, 3))
    upper = tuple(int(part or 0) for part in bounds.group(4, 5, 6))
    assert lower < upper, f"upper bound is not greater than the lower bound: {requires[0]}"


def test_dependency_declarations_are_minimal() -> None:
    """There are no runtime dependencies, and the development dependencies are four tools."""
    pyproject = load_pyproject()
    project = pyproject_value(pyproject, "project")

    assert project.get("dependencies") == [], "runtime dependencies are not an empty list"
    assert "optional-dependencies" not in project, "optional dependencies table is present"
    groups = pyproject_value(pyproject, "dependency-groups")
    assert set(groups) == {"dev"}, f"dependency groups are not just dev: {sorted(groups)}"
    names = {re.split(r"[^A-Za-z0-9._-]", requirement, maxsplit=1)[0] for requirement in groups["dev"]}
    assert names == {"coverage", "mypy", "pytest", "ruff"}, f"development dependencies are not the four tools: {sorted(names)}"


def test_r008_python_support_declarations_agree() -> None:
    """R-008: Every place that states the supported Python range gives the same value."""
    pyproject = load_pyproject()
    requires_python = pyproject_value(pyproject, "project", "requires-python")
    minors = python_classifier_minors(pyproject)

    assert requires_python == ">=3.11", f"requires-python does not have the lower bound 3.11: {requires_python}"
    assert minors == {"3.11", "3.12", "3.13", "3.14", "3.15"}, f"Python classifiers are not 3.11 through 3.15: {sorted(minors)}"
    assert pyproject_value(pyproject, "tool", "ruff", "target-version") == "py311", "ruff target-version is not py311"
    assert pyproject_value(pyproject, "tool", "mypy", "python_version") == "3.11", "mypy python_version is not 3.11"
    pinned = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert pinned == "3.11", f".python-version is not 3.11: {pinned}"


def test_project_urls_include_changelog() -> None:
    """The changelog link in the package metadata points to the `CHANGELOG.md` that exists in the repository.

    The part after `blob/<branch>/` in the link is read as the repository path.
    """
    changelog = pyproject_value(load_pyproject(), "project", "urls").get("Changelog", "")
    found = re.fullmatch(r"https://github\.com/[^/]+/[^/]+/blob/[^/]+/(.+)", changelog)

    assert found is not None, f"Changelog link is not a file URL in a GitHub repository: {changelog!r}"
    assert found[1] == "CHANGELOG.md" and (ROOT / found[1]).is_file(), (
        f"Changelog link does not point to CHANGELOG.md in the repository: {found[1]}"
    )


# A version ends in a pre-release marker such as `rc1`, `b2`, `a1` or `.dev3` until the final release.
PRE_RELEASE = re.compile(r"(?:a|b|rc|\.dev)\d+$")


def test_development_status_matches_version() -> None:
    """A pre-release version carries the Beta classifier, and a final release carries Production/Stable.

    PyPI shows the classifier next to the version, so a final release must not stay marked as Beta.
    """
    pyproject = load_pyproject()
    version = pyproject_value(pyproject, "project", "version")
    statuses = [name for name in pyproject_value(pyproject, "project", "classifiers") if name.startswith("Development Status ::")]
    expected = "Development Status :: 4 - Beta" if PRE_RELEASE.search(version) else "Development Status :: 5 - Production/Stable"

    assert statuses == [expected], f"version {version} should have the classifier {expected!r}, not {statuses}"
