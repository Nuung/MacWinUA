"""모든 시험에 걸리는 보호막(오프라인 환경 변수, 루프백 밖 연결 차단)을 확인한다."""

import os
import socket

import pytest

from tests.conftest import NetworkGuardError


def test_network_guard_rejects_non_loopback_connect() -> None:
    """루프백이 아닌 주소로 가는 연결은 보호막이 막고, 실제 연결은 시작도 하지 않는다."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        # 보호막이 없어도 시험이 멈추지 않게 기다리지 않는 소켓으로 둔다.
        sock.settimeout(0)
        # 192.0.2.1은 문서용으로 떼어 둔 주소(TEST-NET-1)라 실제 호스트가 없다.
        with pytest.raises(NetworkGuardError, match=r"192\.0\.2\.1"):
            sock.connect(("192.0.2.1", 80))
        # 운영체제는 연결을 시작할 때 로컬 포트를 잡는다. 0이면 패킷이 나가지 않은 것이다.
        assert sock.getsockname()[1] == 0, f"실제 연결을 시작해 로컬 포트가 잡힘: {sock.getsockname()}"


def test_offline_env_is_set_for_every_test() -> None:
    """시험은 따로 청하지 않아도 오프라인 환경 변수가 켜진 채로 돈다."""
    assert os.environ.get("MACWINUA_OFFLINE") == "1", f"MACWINUA_OFFLINE이 1이 아님: {os.environ.get('MACWINUA_OFFLINE')!r}"
