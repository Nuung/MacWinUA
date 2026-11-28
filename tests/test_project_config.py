"""프로젝트 설정 파일의 선언을 확인한다."""

import pathlib
import re
import tomllib
from typing import Any

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_pyproject() -> dict[str, Any]:
    """저장소 루트의 pyproject.toml을 읽어 돌려준다."""
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyproject_uses_only_pep621_and_pep735_tables() -> None:
    """Poetry 전용 표 없이 표준 표만 쓴다."""
    pyproject = load_pyproject()

    assert "poetry" not in pyproject.get("tool", {}), "[tool.poetry] 표가 남아 있음"
    assert "project" in pyproject, "PEP 621 [project] 표가 없음"
    assert "dependency-groups" in pyproject, "PEP 735 [dependency-groups] 표가 없음"


@pytest.mark.parametrize("name", ["poetry.lock", ".pre-commit-config.yaml"])
def test_retired_tooling_files_are_absent(name: str) -> None:
    """퇴역한 도구의 파일이 저장소에 남아 있지 않다."""
    assert not (ROOT / name).exists(), f"퇴역한 도구 파일이 남아 있음: {name}"


def test_build_backend_is_uv_build_with_upper_bound() -> None:
    """빌드 백엔드는 상한이 있는 uv_build 하나다."""
    build_system = load_pyproject()["build-system"]

    assert build_system["build-backend"] == "uv_build", "빌드 백엔드가 uv_build가 아님"
    requires = build_system["requires"]
    assert len(requires) == 1, f"빌드 요구 사항이 하나가 아님: {requires}"
    bounds = re.fullmatch(r"uv_build>=(\d+)\.(\d+)\.\d+,<(\d+)\.(\d+)", requires[0])
    assert bounds is not None, f"uv_build 하한과 상한 형식이 아님: {requires[0]}"
    lower = (int(bounds[1]), int(bounds[2]))
    upper = (int(bounds[3]), int(bounds[4]))
    assert lower < upper, f"상한이 하한보다 크지 않음: {requires[0]}"


def test_dependency_declarations_are_minimal() -> None:
    """런타임 의존은 없고 개발 의존은 도구 네 개뿐이다."""
    pyproject = load_pyproject()
    project = pyproject["project"]

    assert project.get("dependencies") == [], "런타임 의존 선언이 빈 목록이 아님"
    assert "optional-dependencies" not in project, "선택 의존 표가 있음"
    groups = pyproject["dependency-groups"]
    assert set(groups) == {"dev"}, f"의존 그룹이 dev 하나가 아님: {sorted(groups)}"
    names = {re.split(r"[^A-Za-z0-9._-]", requirement, maxsplit=1)[0] for requirement in groups["dev"]}
    assert names == {"coverage", "mypy", "pytest", "ruff"}, f"개발 의존이 도구 네 개가 아님: {sorted(names)}"


def test_r008_python_support_declarations_agree() -> None:
    """R-008: Python 지원 범위를 적은 곳이 모두 같은 값을 말한다."""
    pyproject = load_pyproject()
    project = pyproject["project"]
    prefix = "Programming Language :: Python :: "
    minors = {name.removeprefix(prefix) for name in project["classifiers"] if name.startswith(prefix + "3.")}

    assert project["requires-python"] == ">=3.11", f"requires-python이 하한 3.11이 아님: {project['requires-python']}"
    assert minors == {"3.11", "3.12", "3.13", "3.14", "3.15"}, f"Python 분류자가 3.11부터 3.15가 아님: {sorted(minors)}"
    assert pyproject["tool"]["ruff"]["target-version"] == "py311", "ruff target-version이 py311이 아님"
    assert pyproject["tool"]["mypy"]["python_version"] == "3.11", "mypy python_version이 3.11이 아님"
    pinned = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert pinned == "3.11", f".python-version이 3.11이 아님: {pinned}"
