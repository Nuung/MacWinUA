"""코드가 지켜야 하는 규칙 가운데 린트와 타입 검사가 보지 못하는 것을 확인한다."""

import ast
import io
import pathlib
import re
import tokenize
from collections.abc import Iterator

from tests.conftest import ROOT

SOURCE_DIRS = ("macwinua", "tests", "tools", "examples")
# 1.0에서 다시 쓰거나 지울 옛 파일이다. 그때까지 아래 검사에서 뺀다.
LEGACY_FILES = frozenset(
    {
        "macwinua/__init__.py",
        "macwinua/core.py",
        "macwinua/ua.py",
        "macwinua/constants.py",
        "macwinua/exceptions.py",
        "tests/test_core.py",
        "tests/test_ua.py",
        "tests/test_integration.py",
        "tests/test_init.py",
        "examples/basic_usage.py",
    }
)
# 도구에게 하는 말이라 사람이 읽는 글이 아닌 주석의 머리말.
TOOL_COMMENT_PREFIXES = ("!", "noqa", "type:", "pragma:", "fmt:", "isort:")
URL_ONLY = re.compile(r"<?https?://\S+>?")
ENGLISH_WORD = re.compile(r"[A-Za-z]{2,}")
HANGUL = re.compile(r"[가-힣]")


def checked_files() -> list[pathlib.Path]:
    """규칙을 지켜야 하는 Python 파일을 돌려준다. 옛 파일은 뺀다."""
    paths = sorted(path for name in SOURCE_DIRS for path in (ROOT / name).rglob("*.py"))
    return [path for path in paths if path.relative_to(ROOT).as_posix() not in LEGACY_FILES]


def comments(source: str) -> Iterator[tuple[int, str]]:
    """사람이 읽는 주석의 줄 번호와 `#`을 뗀 글을 차례로 낸다. 도구 주석과 URL만 있는 주석은 뺀다."""
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        text = token.string.removeprefix("#").strip()
        if text.startswith(TOOL_COMMENT_PREFIXES) or URL_ONLY.fullmatch(text):
            continue
        yield token.start[0], text


def docstrings(source: str) -> Iterator[tuple[int, str]]:
    """모듈, 클래스, 함수 docstring의 줄 번호와 글을 차례로 낸다."""
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        text = ast.get_docstring(node, clean=False)
        if text is not None:
            yield node.body[0].lineno, text


def test_r021_comments_and_docstrings_are_korean() -> None:
    """R-021: 주석과 docstring에 영어 낱말이 있으면 한글도 함께 있어야 한다."""
    violations: list[str] = []
    for path in checked_files():
        source = path.read_text(encoding="utf-8")
        for line, text in [*comments(source), *docstrings(source)]:
            if ENGLISH_WORD.search(text) and not HANGUL.search(text):
                violations.append(f"{path.relative_to(ROOT)}:{line}: {text.strip().splitlines()[0]}")

    assert not violations, "한글 없이 영어로만 쓴 주석이나 docstring:\n" + "\n".join(violations)
