"""코드가 지켜야 하는 규칙 가운데 린트와 타입 검사가 보지 못하는 것을 확인한다."""

import ast
import importlib.resources
import importlib.util
import io
import pathlib
import re
import tokenize
from collections.abc import Callable, Iterator

import pytest

from tests._support import HANGUL, ROOT, load_pyproject, pyproject_value

SOURCE_DIRS = ("macwinua", "tests", "tools", "examples")
# 1.0에서 다시 쓸 옛 파일이다. 그때까지 아래 검사에서 뺀다.
LEGACY_FILES = frozenset({"examples/basic_usage.py"})
# 도구에게 하는 말이라 사람이 읽는 글이 아닌 주석의 머리말.
TOOL_COMMENT_PREFIXES = ("!", "noqa", "type:", "pragma:", "fmt:", "isort:")
URL_ONLY = re.compile(r"<?https?://\S+>?")
ENGLISH_WORD = re.compile(r"[A-Za-z]{2,}")
# 가운뎃점 셋(U+00B7, U+318D, U+30FB)과 줄표 둘(U+2013, U+2014).
FORBIDDEN_CHARACTERS = re.compile("[\u00b7\u318d\u30fb\u2013\u2014]")
# 명령줄 옵션 머리의 하이픈 둘은 글이 아니라 코드라서 센 뒤에 뺀다.
OPTION_PREFIX = re.compile(r"(?<![\w-])--(?=[A-Za-z])")
HYPHEN_RUN = re.compile(r"-{2,}")
# 마크다운에서 글이 아닌 부분이다. 코드 블록 울타리, 백틱 코드, 표의 머리줄 아래에 하이픈과 세로 막대로 그은 구분줄.
MARKDOWN_FENCE = re.compile(r"\s*```")
MARKDOWN_CODE_SPAN = re.compile(r"`[^`]*`")
MARKDOWN_TABLE_DIVIDER = re.compile(r"\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-*:?\s*")
PACKAGE = "macwinua"
# 모듈마다 패키지 안에서 import해도 되는 모듈. 의존은 안쪽(값 규칙과 자료)으로만 향한다.
PACKAGE_IMPORTS: dict[str, frozenset[str]] = {
    "_release_schedule": frozenset(),
    "_chrome": frozenset(),
    "_adapters": frozenset({"_chrome"}),
    "_generator": frozenset({"_chrome", "_adapters", "_release_schedule"}),
    # 공개 입구다. 예외와 생성기를 다시 내보내고, 버전을 읽으려고 바깥 층을 쓴다.
    "__init__": frozenset({"_chrome", "_generator", "_adapters"}),
}
# 안쪽 모듈은 네트워크, 파일, 환경 변수에 닿지 않게 표준 라이브러리도 이 목록만 쓴다.
INNER_STDLIB: dict[str, frozenset[str]] = {
    "_release_schedule": frozenset({"datetime"}),
    "_chrome": frozenset({"bisect", "collections.abc", "dataclasses", "datetime", "typing"}),
}
CLOCK_CALLS = frozenset({"today", "now", "utcnow"})
# 0.5에 있던 모듈이다. 1.0은 밑줄로 시작하는 모듈만 둔다.
REMOVED_MODULES = ("core", "ua", "constants", "exceptions")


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


def markdown_prose(source: str) -> Iterator[tuple[int, str]]:
    """마크다운에서 사람이 읽는 글의 줄 번호와 글을 차례로 낸다. 코드 블록, 백틱 코드, 표 구분줄은 뺀다."""
    in_code_block = False
    for number, line in enumerate(source.splitlines(), start=1):
        if MARKDOWN_FENCE.match(line):
            in_code_block = not in_code_block
            continue
        if in_code_block or MARKDOWN_TABLE_DIVIDER.fullmatch(line):
            continue
        yield number, MARKDOWN_CODE_SPAN.sub("", line)


def imported_modules(tree: ast.Module) -> set[str]:
    """모듈이 import하는 모듈의 전체 이름을 돌려준다. 상대 import는 패키지 이름을 붙여 푼다."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = ".".join(part for part in (PACKAGE if node.level else "", node.module or "") if part)
            if base == PACKAGE:
                # `from 패키지 import 이름` 꼴은 가져온 이름이 하위 모듈이다.
                names.update(f"{PACKAGE}.{alias.name}" for alias in node.names)
            else:
                names.add(base)
    return names


def test_r021_comments_and_docstrings_are_korean() -> None:
    """R-021: 주석과 docstring에 영어 낱말이 있으면 한글도 함께 있어야 한다."""
    violations: list[str] = []
    for path in checked_files():
        source = path.read_text(encoding="utf-8")
        for line, text in [*comments(source), *docstrings(source)]:
            if ENGLISH_WORD.search(text) and not HANGUL.search(text):
                violations.append(f"{path.relative_to(ROOT)}:{line}: {text.strip().splitlines()[0]}")

    assert not violations, "한글 없이 영어로만 쓴 주석이나 docstring:\n" + "\n".join(violations)


@pytest.mark.parametrize(
    ("files", "extract"),
    [
        pytest.param(checked_files, comments, id="code-comments"),
        pytest.param(checked_files, docstrings, id="docstrings"),
        pytest.param(lambda: [ROOT / "README.md"], markdown_prose, id="README.md"),
        pytest.param(lambda: [ROOT / "CHANGELOG.md"], markdown_prose, id="CHANGELOG.md"),
    ],
)
def test_prose_has_no_forbidden_punctuation(
    files: Callable[[], list[pathlib.Path]], extract: Callable[[str], Iterator[tuple[int, str]]]
) -> None:
    """주석, docstring, 문서의 글에 가운뎃점, 줄표, 두 개 이상 이어진 하이픈을 쓰지 않는다.

    검사할 파일과 글을 뽑는 법은 매개변수다.
    """
    violations: list[str] = []
    for path in files():
        for line, text in extract(path.read_text(encoding="utf-8")):
            if FORBIDDEN_CHARACTERS.search(text) or HYPHEN_RUN.search(OPTION_PREFIX.sub("", text)):
                violations.append(f"{path.relative_to(ROOT)}:{line}: {text.strip().splitlines()[0]}")

    assert not violations, "글에 쓰지 않는 문장 부호가 있음:\n" + "\n".join(violations)


def test_no_builtin_dunder_import_calls() -> None:
    """`__import__`를 불러 모듈을 싣지 않는다. 이 호출은 린트의 금지 목록이 잡지 못한다."""
    violations: list[str] = []
    for path in checked_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            called = node.func
            name = called.id if isinstance(called, ast.Name) else called.attr if isinstance(called, ast.Attribute) else ""
            if name == "__import__":
                violations.append(f"{path.relative_to(ROOT)}:{node.lineno}")

    assert not violations, "`__import__` 호출이 있음:\n" + "\n".join(violations)


def test_legacy_exclusion_list_is_consistent() -> None:
    """옛 파일 목록은 ruff 제외 목록, mypy 예외 목록, 이 파일의 목록 세 곳에서 같다."""
    pyproject = load_pyproject()

    ruff_excluded = set(pyproject_value(pyproject, "tool", "ruff", "extend-exclude"))
    assert ruff_excluded == LEGACY_FILES, f"ruff extend-exclude가 옛 파일 목록과 다름: {sorted(ruff_excluded ^ LEGACY_FILES)}"

    # mypy는 files에 적은 디렉터리만 보므로, 그 밖의 옛 파일은 예외 목록에 없어야 한다.
    mypy_roots = tuple(f"{name}/" for name in pyproject_value(pyproject, "tool", "mypy", "files"))
    expected_modules = {
        path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
        for path in LEGACY_FILES
        if path.startswith(mypy_roots)
    }
    # 예외로 둘 옛 파일이 없으면 예외 절 자체를 두지 않는다.
    overrides = pyproject_value(pyproject, "tool", "mypy").get("overrides", [])
    ignored_modules = {module for override in overrides if override.get("ignore_errors") for module in override["module"]}
    assert ignored_modules == expected_modules, (
        f"mypy 예외 목록이 옛 파일 목록과 다름: {sorted(ignored_modules ^ expected_modules)}"
    )


def test_imports_follow_allowed_direction() -> None:
    """패키지 모듈은 층 표가 허락한 모듈만 import하고, 안쪽 모듈은 허락한 표준 라이브러리만 쓴다."""
    violations: list[str] = []
    for path in checked_files():
        if path.parent != ROOT / PACKAGE:
            continue
        name = path.stem
        if name not in PACKAGE_IMPORTS:
            violations.append(f"{name}: 층 표에 없는 모듈")
            continue
        for imported in sorted(imported_modules(ast.parse(path.read_text(encoding="utf-8")))):
            if imported == PACKAGE or imported.startswith(f"{PACKAGE}."):
                # 패키지 자체를 import하면 둘째 마디가 없어 빈 이름이 되고, 어느 층에도 없어 위반이다.
                target = imported.removeprefix(PACKAGE).removeprefix(".").partition(".")[0]
                if target not in PACKAGE_IMPORTS[name]:
                    violations.append(f"{name}: 패키지 안에서 허락하지 않은 import: {imported}")
            elif name in INNER_STDLIB and imported not in INNER_STDLIB[name]:
                violations.append(f"{name}: 안쪽 모듈에 허락하지 않은 import: {imported}")

    assert not violations, "의존 방향 위반:\n" + "\n".join(violations)


def test_chrome_module_does_not_call_clock() -> None:
    """값 규칙 모듈은 시계를 직접 읽지 않는다. 날짜는 부르는 쪽이 넘긴다."""
    tree = ast.parse((ROOT / PACKAGE / "_chrome.py").read_text(encoding="utf-8"))

    violations = [
        f"{node.lineno}번째 줄: {node.func.attr}()"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CLOCK_CALLS
    ]
    assert not violations, "_chrome이 시계를 직접 부름:\n" + "\n".join(violations)


def test_r005_package_has_no_legacy_modules_or_data() -> None:
    """R-005: 0.5의 모듈과 쓰이지 않던 캐시 파일은 패키지에 없다. 패키지 디렉터리의 파일은 배포물에 그대로 실린다."""
    importable = [name for name in REMOVED_MODULES if importlib.util.find_spec(f"{PACKAGE}.{name}") is not None]
    assert not importable, f"0.5의 모듈을 아직 import할 수 있음: {importable}"

    data_files = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / PACKAGE).rglob("*.json"))
    assert not data_files, f"패키지 안에 JSON 자료 파일이 있음: {data_files}"


def test_r031_package_has_py_typed_marker() -> None:
    """R-031: 패키지에 타입 표시 파일 `py.typed`가 있다. 없으면 사용자의 타입 검사기가 이 패키지의 타입 주석을 읽지 않는다."""
    marker = importlib.resources.files(PACKAGE).joinpath("py.typed")

    assert marker.is_file(), f"패키지 안에 py.typed가 없음: {marker}"
