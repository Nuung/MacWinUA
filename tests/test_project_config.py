"""프로젝트 설정 파일의 선언을 확인한다."""

import re

import pytest

from tests._support import ROOT, load_pyproject, pyproject_value, python_classifier_minors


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
    pyproject = load_pyproject()

    assert pyproject_value(pyproject, "build-system", "build-backend") == "uv_build", "빌드 백엔드가 uv_build가 아님"
    requires = pyproject_value(pyproject, "build-system", "requires")
    assert len(requires) == 1, f"빌드 요구 사항이 하나가 아님: {requires}"
    # 상한은 <1, <0.14, <1.0.0처럼 자리 수가 달라도 받고, 빠진 자리는 0으로 본다.
    bounds = re.fullmatch(r"uv_build>=(\d+)\.(\d+)\.(\d+),<(\d+)(?:\.(\d+))?(?:\.(\d+))?", requires[0])
    assert bounds is not None, f"uv_build 하한과 상한 형식이 아님: {requires[0]}"
    lower = tuple(int(part) for part in bounds.group(1, 2, 3))
    upper = tuple(int(part or 0) for part in bounds.group(4, 5, 6))
    assert lower < upper, f"상한이 하한보다 크지 않음: {requires[0]}"


def test_dependency_declarations_are_minimal() -> None:
    """런타임 의존은 없고 개발 의존은 도구 네 개뿐이다."""
    pyproject = load_pyproject()
    project = pyproject_value(pyproject, "project")

    assert project.get("dependencies") == [], "런타임 의존 선언이 빈 목록이 아님"
    assert "optional-dependencies" not in project, "선택 의존 표가 있음"
    groups = pyproject_value(pyproject, "dependency-groups")
    assert set(groups) == {"dev"}, f"의존 그룹이 dev 하나가 아님: {sorted(groups)}"
    names = {re.split(r"[^A-Za-z0-9._-]", requirement, maxsplit=1)[0] for requirement in groups["dev"]}
    assert names == {"coverage", "mypy", "pytest", "ruff"}, f"개발 의존이 도구 네 개가 아님: {sorted(names)}"


def test_r008_python_support_declarations_agree() -> None:
    """R-008: Python 지원 범위를 적은 곳이 모두 같은 값을 말한다."""
    pyproject = load_pyproject()
    requires_python = pyproject_value(pyproject, "project", "requires-python")
    minors = python_classifier_minors(pyproject)

    assert requires_python == ">=3.11", f"requires-python이 하한 3.11이 아님: {requires_python}"
    assert minors == {"3.11", "3.12", "3.13", "3.14", "3.15"}, f"Python 분류자가 3.11부터 3.15가 아님: {sorted(minors)}"
    assert pyproject_value(pyproject, "tool", "ruff", "target-version") == "py311", "ruff target-version이 py311이 아님"
    assert pyproject_value(pyproject, "tool", "mypy", "python_version") == "3.11", "mypy python_version이 3.11이 아님"
    pinned = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert pinned == "3.11", f".python-version이 3.11이 아님: {pinned}"


def test_project_urls_include_changelog() -> None:
    """패키지 정보의 변경 기록 링크는 저장소에 실제로 있는 `CHANGELOG.md`를 가리킨다.

    링크의 `blob/<브랜치>/` 뒤를 저장소 경로로 본다.
    """
    changelog = pyproject_value(load_pyproject(), "project", "urls").get("Changelog", "")
    found = re.fullmatch(r"https://github\.com/[^/]+/[^/]+/blob/[^/]+/(.+)", changelog)

    assert found is not None, f"Changelog 링크가 GitHub 저장소의 파일 주소가 아님: {changelog!r}"
    assert found[1] == "CHANGELOG.md" and (ROOT / found[1]).is_file(), (
        f"Changelog 링크가 저장소의 CHANGELOG.md를 가리키지 않음: {found[1]}"
    )
