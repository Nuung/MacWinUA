"""Check the code rules that lint and type checking cannot see."""

import ast
import importlib.resources
import importlib.util
import io
import pathlib
import re
import tokenize
from collections.abc import Callable, Iterator

import pytest

from tests._support import HANGUL, ROOT, load_pyproject, pyproject_value, workflow_files

SOURCE_DIRS = ("macwinua", "tests", "tools", "examples")
# Comment prefixes that address a tool, so the comment is not prose for people.
TOOL_COMMENT_PREFIXES = ("!", "noqa", "type:", "pragma:", "fmt:", "isort:")
URL_ONLY = re.compile(r"<?https?://\S+>?")
# Three middle dots (U+00B7, U+318D, U+30FB) and two dashes (U+2013, U+2014).
FORBIDDEN_CHARACTERS = re.compile("[\u00b7\u318d\u30fb\u2013\u2014]")
# The two hyphens that start a command-line option are code, not prose, so they are removed before counting.
OPTION_PREFIX = re.compile(r"(?<![\w-])--(?=[A-Za-z])")
HYPHEN_RUN = re.compile(r"-{2,}")
# Parts of Markdown that are not prose: code block fences, backtick code, and the divider line
# of hyphens and vertical bars under a table header.
MARKDOWN_FENCE = re.compile(r"\s*```")
MARKDOWN_CODE_SPAN = re.compile(r"`[^`]*`")
MARKDOWN_TABLE_DIVIDER = re.compile(r"\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-*:?\s*")
# A YAML or TOML comment: from a `#` at the start of a line or after whitespace to the end of the line.
HASH_COMMENT = re.compile(r"(?:^|\s)#(.*)$")
PACKAGE = "macwinua"
# For each module, the modules it may import inside the package. Dependencies point inward only (value rules and data).
PACKAGE_IMPORTS: dict[str, frozenset[str]] = {
    "_release_schedule": frozenset(),
    "_chrome": frozenset(),
    "_adapters": frozenset({"_chrome"}),
    "_generator": frozenset({"_chrome", "_adapters", "_release_schedule"}),
    # The public entry point. It re-exports the exception and the generator, and uses the outer layer to read the version.
    "__init__": frozenset({"_chrome", "_generator", "_adapters"}),
}
# Inner modules use only these standard library modules, so they never touch the network, files, or environment variables.
INNER_STDLIB: dict[str, frozenset[str]] = {
    "_release_schedule": frozenset({"datetime"}),
    "_chrome": frozenset({"bisect", "collections.abc", "dataclasses", "datetime", "typing"}),
}
CLOCK_CALLS = frozenset({"today", "now", "utcnow"})
# Modules that existed in 0.5. Version 1.0 keeps only modules whose names start with an underscore.
REMOVED_MODULES = ("core", "ua", "constants", "exceptions")


def checked_files() -> list[pathlib.Path]:
    """Return the Python files the rules apply to."""
    return sorted(path for name in SOURCE_DIRS for path in (ROOT / name).rglob("*.py"))


def comments(source: str) -> Iterator[tuple[int, str]]:
    """Yield the line number and the text without `#` of each comment meant for people.

    Tool comments and comments that hold only a URL are skipped.
    """
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        text = token.string.removeprefix("#").strip()
        if text.startswith(TOOL_COMMENT_PREFIXES) or URL_ONLY.fullmatch(text):
            continue
        yield token.start[0], text


def docstrings(source: str) -> Iterator[tuple[int, str]]:
    """Yield the line number and text of each module, class, and function docstring."""
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        text = ast.get_docstring(node, clean=False)
        if text is not None:
            yield node.body[0].lineno, text


def markdown_prose(source: str) -> Iterator[tuple[int, str]]:
    """Yield the line number and text of each line of Markdown prose. Code blocks, backtick code, and table dividers are skipped.

    An odd number of code block fences leaves text after the unclosed block unchecked,
    so the function fails after reading everything.
    """
    in_code_block = False
    for number, line in enumerate(source.splitlines(), start=1):
        if MARKDOWN_FENCE.match(line):
            in_code_block = not in_code_block
            continue
        if in_code_block or MARKDOWN_TABLE_DIVIDER.fullmatch(line):
            continue
        yield number, MARKDOWN_CODE_SPAN.sub("", line)
    assert not in_code_block, "an odd number of code block fences leaves the text after the unclosed block unchecked"


def hash_comments(source: str) -> Iterator[tuple[int, str]]:
    """Yield the line number and the text without `#` of each `#` comment in a YAML or TOML file."""
    for number, line in enumerate(source.splitlines(), start=1):
        found = HASH_COMMENT.search(line)
        if found is not None:
            yield number, found[1].strip()


def imported_modules(tree: ast.Module) -> set[str]:
    """Return the full names of the modules a module imports. Relative imports are resolved with the package name."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = ".".join(part for part in (PACKAGE if node.level else "", node.module or "") if part)
            if base == PACKAGE:
                # In the form `from package import name`, the imported name is a submodule.
                names.update(f"{PACKAGE}.{alias.name}" for alias in node.names)
            else:
                names.add(base)
    return names


def test_r021_comments_docstrings_and_description_have_no_hangul() -> None:
    """R-021: Comments, docstrings, and the package description contain no Hangul. The description is the summary PyPI shows."""
    violations: list[str] = []
    for path in checked_files():
        source = path.read_text(encoding="utf-8")
        for line, text in [*comments(source), *docstrings(source)]:
            if HANGUL.search(text):
                violations.append(f"{path.relative_to(ROOT)}:{line}: {text.strip().splitlines()[0]}")
    description = pyproject_value(load_pyproject(), "project", "description")
    if HANGUL.search(description):
        violations.append(f"description in pyproject.toml: {description}")

    assert not violations, "comments, docstrings, or package description with Hangul:\n" + "\n".join(violations)


@pytest.mark.parametrize(
    ("files", "extract"),
    [
        pytest.param(checked_files, comments, id="code-comments"),
        pytest.param(checked_files, docstrings, id="docstrings"),
        pytest.param(lambda: [ROOT / "README.md"], markdown_prose, id="README.md"),
        pytest.param(lambda: [ROOT / "CHANGELOG.md"], markdown_prose, id="CHANGELOG.md"),
        pytest.param(lambda: [ROOT / "SECURITY.md"], markdown_prose, id="SECURITY.md"),
        # R-052: Also check the defect ledger, workflow comments, and `pyproject.toml` comments.
        # Before the fix they were not checked.
        pytest.param(lambda: [ROOT / "docs" / "review-1.0.0.md"], markdown_prose, id="docs/review-1.0.0.md"),
        pytest.param(workflow_files, hash_comments, id="workflow-comments"),
        pytest.param(lambda: [ROOT / "pyproject.toml"], hash_comments, id="pyproject.toml-comments"),
    ],
)
def test_prose_has_no_forbidden_punctuation(
    files: Callable[[], list[pathlib.Path]], extract: Callable[[str], Iterator[tuple[int, str]]]
) -> None:
    """Comments, docstrings, and documentation prose contain no middle dots, dashes, or runs of two or more hyphens.

    The files to check and the way to extract their prose are parameters.
    """
    violations: list[str] = []
    for path in files():
        for line, text in extract(path.read_text(encoding="utf-8")):
            if FORBIDDEN_CHARACTERS.search(text) or HYPHEN_RUN.search(OPTION_PREFIX.sub("", text)):
                violations.append(f"{path.relative_to(ROOT)}:{line}: {text.strip().splitlines()[0]}")

    assert not violations, "prose contains forbidden punctuation:\n" + "\n".join(violations)


def test_no_builtin_dunder_import_calls() -> None:
    """Code does not load modules by calling `__import__`. The lint ban list cannot catch this call."""
    violations: list[str] = []
    for path in checked_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            called = node.func
            name = called.id if isinstance(called, ast.Name) else called.attr if isinstance(called, ast.Attribute) else ""
            if name == "__import__":
                violations.append(f"{path.relative_to(ROOT)}:{node.lineno}")

    assert not violations, "`__import__` call found:\n" + "\n".join(violations)


def test_imports_follow_allowed_direction() -> None:
    """Package modules import only the modules the layer table allows.

    Inner modules use only the allowed standard library modules.
    """
    violations: list[str] = []
    for path in checked_files():
        if path.parent != ROOT / PACKAGE:
            continue
        name = path.stem
        if name not in PACKAGE_IMPORTS:
            violations.append(f"{name}: module is not in the layer table")
            continue
        for imported in sorted(imported_modules(ast.parse(path.read_text(encoding="utf-8")))):
            if imported == PACKAGE or imported.startswith(f"{PACKAGE}."):
                # Importing the package itself leaves no second part, so the name is empty
                # and belongs to no layer, which is a violation.
                target = imported.removeprefix(PACKAGE).removeprefix(".").partition(".")[0]
                if target not in PACKAGE_IMPORTS[name]:
                    violations.append(f"{name}: import not allowed inside the package: {imported}")
            elif name in INNER_STDLIB and imported not in INNER_STDLIB[name]:
                violations.append(f"{name}: import not allowed in an inner module: {imported}")

    assert not violations, "dependency direction violations:\n" + "\n".join(violations)


def test_chrome_module_does_not_call_clock() -> None:
    """The value rules module never reads the clock. The caller passes the date."""
    tree = ast.parse((ROOT / PACKAGE / "_chrome.py").read_text(encoding="utf-8"))

    violations = [
        f"line {node.lineno}: {node.func.attr}()"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CLOCK_CALLS
    ]
    assert not violations, "_chrome calls the clock directly:\n" + "\n".join(violations)


def test_r005_package_has_no_legacy_modules_or_data() -> None:
    """R-005: The package has no 0.5 modules and no unused cache files.

    Every file in the package directory ships in the distribution.
    """
    importable = [name for name in REMOVED_MODULES if importlib.util.find_spec(f"{PACKAGE}.{name}") is not None]
    assert not importable, f"a 0.5 module can still be imported: {importable}"

    data_files = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / PACKAGE).rglob("*.json"))
    assert not data_files, f"JSON data file found in the package: {data_files}"


def test_r031_package_has_py_typed_marker() -> None:
    """R-031: The package has the type marker file `py.typed`.

    Without it, a user's type checker does not read this package's type annotations.
    """
    marker = importlib.resources.files(PACKAGE).joinpath("py.typed")

    assert marker.is_file(), f"py.typed is missing from the package: {marker}"
