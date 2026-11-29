"""시험 모듈을 읽는 동안 거는 보호막. pytest 설정의 `-p`로 맨 먼저 읽혀, conftest와 시험 모듈이 import되기 전에 건다.

시험마다 거는 보호막 고정물은 시험이 돌 때에만 걸린다. 그 앞, 곧 conftest와 시험 모듈과 패키지를 import하는 동안에도
오프라인 환경 변수를 켜고 루프백 밖 연결과 이름 조회를 막는다. 수집이 끝나면 되돌리고, 그 뒤는 시험마다 거는 고정물이 맡는다.
"""

import pytest

from tests._support import guard_network

# 수집 동안 바꾼 것을 기억해 두었다가 수집이 끝나면 되돌린다.
_PATCH = pytest.MonkeyPatch()


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests() -> None:
    """처음 읽는 conftest보다 먼저 보호막을 건다."""
    guard_network(_PATCH, [])


def pytest_collection_finish() -> None:
    """시험 수집이 끝나면 보호막을 거둔다."""
    _PATCH.undo()
