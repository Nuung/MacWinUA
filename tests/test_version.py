"""버전 번호가 `pyproject.toml` 한 곳에만 적혀 있고 패키지가 그 값을 알려 주는지 확인한다."""

import ast
import re

import macwinua
from tests._support import ROOT, load_pyproject, pyproject_value

# 마침표로 이은 숫자 둘 이상으로 된 버전 꼴이다. 끝에 `rc1` 같은 시험판 표시가 붙은 것도 잡는다.
VERSION_SHAPED = re.compile(r"\d+(\.\d+)+([a-z]+\d*)*")


def test_r016_package_has_no_version_literal() -> None:
    """R-016: 패키지 코드에는 버전 꼴의 문자열이 없다. 버전은 `pyproject.toml`에만 적고 패키지는 설치 정보에서 읽는다."""
    violations: list[str] = []
    for path in sorted((ROOT / "macwinua").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and VERSION_SHAPED.fullmatch(node.value.strip()):
                violations.append(f"{path.relative_to(ROOT)}:{node.lineno}: {node.value!r}")

    assert not violations, "패키지 안에 버전 꼴의 문자열이 있음:\n" + "\n".join(violations)


def test_r016_version_matches_pyproject() -> None:
    """R-016: 패키지가 알려 주는 `__version__`은 `pyproject.toml`에 적은 버전과 같다."""
    declared = pyproject_value(load_pyproject(), "project", "version")

    assert macwinua.__version__ == declared, f"__version__이 pyproject.toml의 버전 {declared!r}와 다름: {macwinua.__version__!r}"
