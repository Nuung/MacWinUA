"""모듈을 읽는 동안 보호막이 걸려 있었는지 적어 두는 탐침 시험.

파일 이름이 수집 규칙에 맞지 않아 기본 실행에는 들지 않고, 보호막 시험이 따로 골라 돌린다.
아래 상태는 이 모듈을 읽는 때, 곧 시험마다 거는 고정물이 걸리기 전에 잰 것이다.
"""

import os
import socket
from collections.abc import Callable

from tests import _collection_guard
from tests._support import NetworkGuardError


def blocked_by_guard(attempt: Callable[[], object]) -> bool:
    """시도가 보호막에 막히면 참이다. 보호막이 없어 다른 오류가 나거나 시도가 그대로 되면 거짓이다."""
    try:
        attempt()
    except NetworkGuardError:
        return True
    except OSError:
        return False
    return False


def connect_with_closed_socket() -> None:
    """닫은 소켓으로 루프백 밖 주소에 연결한다. 보호막이 없어도 운영체제가 바로 거부해 패킷이 나가지 않는다."""
    closed = socket.socket()
    closed.close()
    closed.connect(("192.0.2.1", 80))


OFFLINE_AT_IMPORT = os.environ.get("MACWINUA_OFFLINE")
CONNECT_BLOCKED_AT_IMPORT = blocked_by_guard(connect_with_closed_socket)
# 숫자 주소라서 보호막이 없어도 DNS 질의는 나가지 않는다.
LOOKUP_BLOCKED_AT_IMPORT = blocked_by_guard(lambda: socket.getaddrinfo("192.0.2.1", 80))
# 일부러 건드린 것이라 수집 단계 보호막이 적어 둔 목록을 비운다. 남겨 두면 보호막이 실행을 실패시킨다.
_collection_guard.BLOCKED.clear()


def test_probe_module_was_imported_under_guard() -> None:
    """이 모듈을 읽는 동안 오프라인 환경 변수가 켜져 있었고, 루프백 밖 연결과 이름 조회가 막혔다."""
    assert OFFLINE_AT_IMPORT == "1", f"모듈을 읽을 때 MACWINUA_OFFLINE이 1이 아님: {OFFLINE_AT_IMPORT!r}"
    assert CONNECT_BLOCKED_AT_IMPORT, "모듈을 읽을 때 루프백 밖 연결을 보호막이 막지 않음"
    assert LOOKUP_BLOCKED_AT_IMPORT, "모듈을 읽을 때 루프백 밖 이름 조회를 보호막이 막지 않음"
