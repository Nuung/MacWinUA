"""여러 시험 파일이 함께 쓰는 저장소 경로, 설정 읽기 도우미, 보호막 오류, 공용 상수."""

import pathlib
import re
import tomllib
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Chromium Dash에서 2026-11-29에 받아 둔 출시 일정 응답이다.
DASH_FIXTURE = ROOT / "tests" / "data" / "chromiumdash-schedule-2026-11-29.json"
HANGUL = re.compile(r"[가-힣]")


class NetworkGuardError(RuntimeError):
    """시험이 루프백 밖으로 연결하거나 이름을 조회하려 할 때 보호막이 내는 오류."""


def load_pyproject() -> dict[str, Any]:
    """저장소 루트의 pyproject.toml을 읽어 돌려준다."""
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def pyproject_value(pyproject: dict[str, Any], *keys: str) -> Any:
    """키 경로의 값을 돌려준다. 경로가 끊기면 어느 항목이 없는지 알리며 실패한다."""
    value: Any = pyproject
    for depth, key in enumerate(keys, start=1):
        assert isinstance(value, dict) and key in value, f"pyproject.toml에 {'.'.join(keys[:depth])} 항목이 없음"
        value = value[key]
    return value


def python_classifier_minors(pyproject: dict[str, Any]) -> set[str]:
    """분류자에 적은 Python 부 버전(예: 3.11)을 돌려준다."""
    prefix = "Programming Language :: Python :: "
    classifiers = pyproject_value(pyproject, "project", "classifiers")
    return {name.removeprefix(prefix) for name in classifiers if name.startswith(prefix + "3.")}
