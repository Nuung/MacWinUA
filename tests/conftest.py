"""여러 시험이 함께 쓰는 저장소 경로와 설정 읽기 도우미."""

import pathlib
import tomllib
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_pyproject() -> dict[str, Any]:
    """저장소 루트의 pyproject.toml을 읽어 돌려준다."""
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def python_classifier_minors(pyproject: dict[str, Any]) -> set[str]:
    """분류자에 적은 Python 부 버전(예: 3.11)을 돌려준다."""
    prefix = "Programming Language :: Python :: "
    return {name.removeprefix(prefix) for name in pyproject["project"]["classifiers"] if name.startswith(prefix + "3.")}
