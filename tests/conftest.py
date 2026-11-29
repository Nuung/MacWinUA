"""모든 시험에 걸리는 보호막 고정물과 그 전용 도우미, 온라인 경로 시험이 청해 쓰는 고정물."""

import gc
import ipaddress
import pathlib
import socket
from collections.abc import Iterator
from typing import Any

import pytest

from macwinua import _adapters
from tests._support import GATE_TIMEOUT_SECONDS, FakeVersionHistoryApi, NetworkGuardError, join_fetch_threads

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
def offline_guard(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """모든 시험을 오프라인 환경 변수를 켠 채로 프록시 없이 돌리고, 루프백 밖으로 나가는 연결과 이름 조회를 막는다.

    막은 시도는 적어 두었다가, 시험이 끝났을 때 남아 있으면 그 시험을 실패시킨다. 막을 때 낸 오류를 누가 삼켜도 드러난다.
    보호막을 일부러 건드리는 시험은 적힌 목록을 받아 확인하고 비운다.
    `live` 표식이 붙은 시험은 실제 네트워크를 써야 하므로 아무것도 걸지 않는다.
    """
    blocked: list[str] = []
    if request.node.get_closest_marker("live") is not None:
        yield blocked
        return
    monkeypatch.setenv("MACWINUA_OFFLINE", "1")
    monkeypatch.setenv("no_proxy", "*")
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    real_connect = socket.socket.connect

    def guarded_connect(self: socket.socket, address: Any) -> None:
        if not is_loopback_address(address):
            blocked.append(f"연결 {address!r}")
            raise NetworkGuardError(f"시험이 루프백이 아닌 주소로 연결하려 함: {address!r}")
        real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    real_getaddrinfo = socket.getaddrinfo

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if not is_loopback_address((host,)):
            blocked.append(f"이름 조회 {host!r}")
            raise NetworkGuardError(f"시험이 루프백이 아닌 호스트의 이름을 조회하려 함: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    yield blocked
    assert not blocked, f"시험이 도는 동안 보호막이 막은 시도가 있음(오류를 삼켰어도 실패로 봄): {blocked}"


@pytest.fixture
def unhurried(monkeypatch: pytest.MonkeyPatch) -> None:
    """라이브러리가 기다리다 그만두는 두 시간 제한을 가짜 API의 게이트 상한보다 길게 늘린다.

    조회 결과를 쓰는 시험이 컴퓨터가 잠깐 느려졌다고 추정값으로 빠지지 않게 한다. 기다림의 끝은 게이트가 정한다.
    """
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    monkeypatch.setattr(_adapters, "_SOCKET_TIMEOUT_SECONDS", 60.0)


@pytest.fixture
def isolated_home(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    """사용자 홈과 캐시 위치를 가리키는 환경 변수를 시험마다 새로 만든 임시 디렉터리로 돌리고 그 디렉터리를 돌려준다.

    캐시 디렉터리를 주지 않은 생성기는 운영체제의 기본 캐시 디렉터리를 쓴다. 시험이 사용자의 실제 캐시에 닿지 않게 한다.
    """
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    return home


@pytest.fixture
def online(monkeypatch: pytest.MonkeyPatch, unhurried: None, isolated_home: pathlib.Path) -> None:
    """보호막이 켜 둔 오프라인 환경 변수를 지운다. 온라인 경로를 타야 하는 시험이 청한다."""
    monkeypatch.delenv("MACWINUA_OFFLINE")


@pytest.fixture
def fake_api(monkeypatch: pytest.MonkeyPatch, isolated_home: pathlib.Path) -> Iterator[FakeVersionHistoryApi]:
    """루프백에 가짜 Version History API를 띄우고 라이브러리가 그쪽으로 묻게 한다.

    조회가 성공하면 캐시 파일이 쓰이므로, 기본 캐시 디렉터리가 임시 디렉터리 아래에 잡히게 홈도 함께 돌린다.
    끝나면 막혀 있는 처리기를 풀고 서버를 닫은 뒤, 라이브러리가 뒤에서 돌리던 조회 스레드가 끝나기를 기다린다.
    그다음 닫지 않은 소켓이 있으면 경고가 나게 쓰레기 수집을 돌린다. 다음 시험으로 넘어가는 조회 스레드는 없다.
    """
    api = FakeVersionHistoryApi()
    monkeypatch.setattr(_adapters, "API_BASE_URL", api.base_url)
    try:
        yield api
    finally:
        api.stop()
        unfinished = join_fetch_threads()
        gc.collect()
    assert not api.gate_timed_out, f"가짜 API의 게이트가 {GATE_TIMEOUT_SECONDS}초 안에 열리지 않아 상한으로 풀림"
    assert not unfinished, f"서버를 닫은 뒤에도 끝나지 않은 조회 스레드가 있음: {unfinished}"
