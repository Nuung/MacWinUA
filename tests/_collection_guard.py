"""시험 모듈을 읽는 동안 거는 보호막. pytest 설정의 `-p`로 맨 먼저 읽혀, conftest와 시험 모듈이 import되기 전에 건다.

시험마다 거는 보호막 고정물은 시험이 돌 때에만 걸린다. 그 앞, 곧 conftest와 시험 모듈과 패키지를 import하는 동안에도
오프라인 환경 변수를 켜고 루프백 밖 연결과 이름 조회를 막는다. 수집이 끝나면 되돌리고, 그 뒤는 시험마다 거는 고정물이 맡는다.
"""

import pytest

from tests._support import guard_network

# 수집 동안 바꾼 것을 기억해 두었다가 수집이 끝나면 되돌린다.
_PATCH = pytest.MonkeyPatch()
# 수집 동안 보호막이 막은 시도다. 막을 때 낸 오류를 누가 삼켜도 수집이 끝날 때 이 목록으로 드러난다.
# 보호막을 일부러 건드리는 탐침은 목록을 확인한 뒤 비운다.
BLOCKED: list[str] = []


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests() -> None:
    """처음 읽는 conftest보다 먼저 보호막을 건다."""
    guard_network(_PATCH, BLOCKED)


def pytest_collection_finish() -> None:
    """시험 수집이 끝나면 보호막을 거둔다. 그동안 막은 시도가 남아 있으면 시험을 돌리지 않고 실행을 실패로 끝낸다."""
    _PATCH.undo()
    if BLOCKED:
        pytest.exit(
            f"시험 모듈을 읽는 동안 보호막이 막은 시도가 있음(오류를 삼켰어도 실패로 봄): {BLOCKED}",
            returncode=pytest.ExitCode.TESTS_FAILED,
        )
