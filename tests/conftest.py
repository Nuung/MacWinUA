"""모든 시험에 걸리는 보호막 고정물과 그 전용 도우미."""

import ipaddress
import socket
from typing import Any

import pytest

from tests._support import NetworkGuardError

# 표준 라이브러리는 프록시 변수를 대문자와 소문자 이름으로 모두 읽는다.
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")


def is_loopback_address(address: Any) -> bool:
    """소켓 주소가 `(호스트, 포트, ...)` 꼴이고 호스트가 루프백 IP이면 참이다."""
    if not isinstance(address, tuple):
        return False
    try:
        return ipaddress.ip_address(address[0]).is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def offline_guard(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """모든 시험을 오프라인 환경 변수를 켠 채로 프록시 없이 돌리고, 루프백 밖으로 나가는 연결과 이름 조회를 막는다.

    `live` 표식이 붙은 시험은 실제 네트워크를 써야 하므로 아무것도 걸지 않는다.
    """
    if request.node.get_closest_marker("live") is not None:
        return
    monkeypatch.setenv("MACWINUA_OFFLINE", "1")
    monkeypatch.setenv("no_proxy", "*")
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    real_connect = socket.socket.connect

    def guarded_connect(self: socket.socket, address: Any) -> None:
        if not is_loopback_address(address):
            raise NetworkGuardError(f"시험이 루프백이 아닌 주소로 연결하려 함: {address!r}")
        real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    real_getaddrinfo = socket.getaddrinfo

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if not is_loopback_address((host,)):
            raise NetworkGuardError(f"시험이 루프백이 아닌 호스트의 이름을 조회하려 함: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
