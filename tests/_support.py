"""여러 시험 파일이 함께 쓰는 저장소 경로, 설정 읽기 도우미, 보호막, 가짜 API 서버, 공용 상수."""

import dataclasses
import http.server
import ipaddress
import pathlib
import re
import socket
import threading
import tomllib
import urllib.error
import urllib.request
from typing import Any

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
# Chromium Dash에서 2026-11-29에 받아 둔 출시 일정 응답이다.
DASH_FIXTURE = ROOT / "tests" / "data" / "chromiumdash-schedule-2026-11-29.json"
# Version History API에서 2026-11-29에 받아 둔 win64 stable의 배포 중 release 응답이다.
# 맨 위 버전은 159지만 가장 큰 비율 그룹(156)에서 158 계열의 비율 합이 0.995, 159 계열은 0.005다.
SERVING_FIXTURE = ROOT / "tests" / "data" / "versionhistory-win64-serving-2026-11-29.json"
# 배포 중 release를 묻는 경로다. 가짜 API는 이 경로에만 답한다.
RELEASES_PATH = "/v1/chrome/platforms/win64/channels/stable/versions/all/releases"
# 가짜 API의 처리기가 게이트가 열리기를 기다리는 상한(초)이다. 시험이 게이트를 열지 않아도 멈추지 않게 한다.
GATE_TIMEOUT_SECONDS = 10.0
# 라이브러리가 뒤에서 API에 묻는 조회 스레드에 붙이는 이름이다.
FETCH_THREAD_NAME = "macwinua-fetch"
HANGUL = re.compile(r"[가-힣]")
# 표준 라이브러리는 프록시 변수를 대문자와 소문자 이름으로 모두 읽는다.
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")


class NetworkGuardError(RuntimeError):
    """시험이 루프백 밖으로 연결하거나 이름을 조회하려 할 때 보호막이 내는 오류."""


def is_loopback_address(address: Any) -> bool:
    """소켓 주소가 `(호스트, 포트, ...)` 꼴이고 호스트가 루프백 IP이면 참이다."""
    if not isinstance(address, tuple):
        return False
    try:
        return ipaddress.ip_address(address[0]).is_loopback
    except ValueError:
        return False


def guard_network(patch: pytest.MonkeyPatch, blocked: list[str]) -> None:
    """오프라인 환경 변수를 켜고 프록시 변수를 지운 뒤, 루프백 밖으로 나가는 연결과 이름 조회를 막는다.

    바꾼 것은 `patch`가 기억해 두었다가 되돌린다. 막은 시도는 `blocked`에 적는다.
    """
    patch.setenv("MACWINUA_OFFLINE", "1")
    patch.setenv("no_proxy", "*")
    for name in PROXY_VARIABLES:
        patch.delenv(name, raising=False)
    real_connect = socket.socket.connect

    def guarded_connect(self: socket.socket, address: Any) -> None:
        if not is_loopback_address(address):
            blocked.append(f"연결 {address!r}")
            raise NetworkGuardError(f"시험이 루프백이 아닌 주소로 연결하려 함: {address!r}")
        real_connect(self, address)

    patch.setattr(socket.socket, "connect", guarded_connect)
    real_getaddrinfo = socket.getaddrinfo

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if not is_loopback_address((host,)):
            blocked.append(f"이름 조회 {host!r}")
            raise NetworkGuardError(f"시험이 루프백이 아닌 호스트의 이름을 조회하려 함: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    patch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)


def record_http_errors(patch: pytest.MonkeyPatch) -> list[urllib.error.HTTPError]:
    """`urllib` 요청이 올린 HTTP 오류를 차례로 담을 목록을 돌려준다. 오류는 담은 뒤 그대로 다시 올린다.

    오류 응답이 닫혔는지(`closed`) 보려고 쓴다. 닫지 않은 오류 응답은 Python 3.14부터 가비지 수집 때 ResourceWarning을 낸다.
    """
    raised: list[urllib.error.HTTPError] = []
    real_open = urllib.request.OpenerDirector.open

    def open_recording_errors(self: urllib.request.OpenerDirector, *args: Any, **kwargs: Any) -> Any:
        try:
            return real_open(self, *args, **kwargs)
        except urllib.error.HTTPError as error:
            raised.append(error)
            raise

    patch.setattr(urllib.request.OpenerDirector, "open", open_recording_errors)
    return raised


@dataclasses.dataclass(frozen=True)
class CannedResponse:
    """가짜 API가 요청 하나에 내는 응답. `declared_length`를 본문보다 길게 적으면 받는 쪽에는 응답이 도중에 끊긴 것으로 보인다.

    `ignores_gate`가 참이면 게이트가 닫혀 있어도 기다리지 않고 바로 낸다. `location`을 주면 그 값을 `Location` 헤더로 낸다.
    `chunked_without_end`가 참이면 본문을 chunked 전송의 조각 하나로 보내고 마지막 조각 없이 연결을 닫는다.
    받는 쪽 `http.client`는 이것을 `IncompleteRead`로 알린다.
    """

    body: bytes
    status: int = 200
    declared_length: int | None = None
    ignores_gate: bool = False
    location: str | None = None
    chunked_without_end: bool = False


@dataclasses.dataclass(frozen=True)
class ReceivedRequest:
    """가짜 API가 받은 요청 하나. `target`은 요청 줄의 경로와 질의이고, 헤더 이름은 소문자로 바꿔 둔다."""

    target: str
    headers: dict[str, str]


class _FakeApiHandler(http.server.BaseHTTPRequestHandler):
    """받은 요청을 서버에 적고 서버가 고른 응답을 낸다."""

    # 요청을 보내지 않는 연결 때문에 처리기 스레드가 끝없이 기다리지 않게 한다.
    timeout = GATE_TIMEOUT_SECONDS

    def do_GET(self) -> None:
        """요청을 적고, 게이트가 열리기를 기다린 뒤 응답을 낸다."""
        assert isinstance(self.server, FakeVersionHistoryApi), "가짜 API가 아닌 서버에 붙은 처리기"
        headers = {name.lower(): value for name, value in self.headers.items()}
        response = self.server.receive(ReceivedRequest(self.path, headers))
        if not response.ignores_gate and not self.server.gate.wait(GATE_TIMEOUT_SECONDS):
            self.server.gate_timed_out = True
        self.send_response(response.status)
        self.send_header("Content-Type", "application/json; charset=UTF-8")
        if response.chunked_without_end:
            self.send_header("Transfer-Encoding", "chunked")
        else:
            length = len(response.body) if response.declared_length is None else response.declared_length
            self.send_header("Content-Length", str(length))
        if response.location is not None:
            self.send_header("Location", response.location)
        self.end_headers()
        if response.chunked_without_end:
            # 조각 크기 줄과 본문만 보낸다. 조각을 끝내는 줄바꿈과 크기 0인 마지막 조각이 없다.
            self.wfile.write(f"{len(response.body):x}\r\n".encode() + response.body)
        else:
            self.wfile.write(response.body)

    def log_message(self, format: str, *args: Any) -> None:
        """요청마다 stderr에 찍는 기본 로그를 끈다."""


class FakeVersionHistoryApi(http.server.ThreadingHTTPServer):
    """루프백의 빈 포트에서 도는 가짜 Version History API.

    받은 요청을 순서대로 적어 두고, 배포 중 release 경로로 온 요청에는 `responses`를 앞에서부터 하나씩 낸다.
    하나가 남으면 그것을 되풀이한다. 처음에는 2026-11-29의 실제 응답 하나가 들어 있다. 다른 경로에는 404를 낸다.
    `gate`를 닫아 두면 처리기가 응답을 내기 전에 멈춰 기다린다. `ignores_gate`인 응답은 기다리지 않는다.
    """

    # `server_close()`가 처리기 스레드가 끝나기를 기다리게 한다. 시험이 끝난 뒤 소켓을 쥔 스레드가 남지 않는다.
    daemon_threads = False

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _FakeApiHandler)
        self.requests: list[ReceivedRequest] = []
        self.responses: list[CannedResponse] = [CannedResponse(SERVING_FIXTURE.read_bytes())]
        self.gate = threading.Event()
        self.gate.set()
        self.gate_timed_out = False
        self._lock = threading.Lock()
        self._arrived = threading.Condition(self._lock)
        self._thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        """이 서버의 주소. 이름 조회 보호막에 걸리지 않게 호스트는 IP 글자로 쓴다."""
        return f"http://127.0.0.1:{self.server_address[1]}"

    def receive(self, request: ReceivedRequest) -> CannedResponse:
        """요청을 적고 그 요청에 낼 응답을 돌려준다."""
        with self._lock:
            self.requests.append(request)
            self._arrived.notify_all()
            if request.target.partition("?")[0] != RELEASES_PATH:
                return CannedResponse(b'{"error": {"code": 404, "status": "NOT_FOUND"}}', status=404)
            if len(self.responses) > 1:
                return self.responses.pop(0)
            return self.responses[0]

    def wait_for_requests(self, count: int) -> bool:
        """받은 요청이 `count`개가 될 때까지 기다린다. 상한 안에 차지 않으면 거짓을 돌려준다."""
        with self._arrived:
            return self._arrived.wait_for(lambda: len(self.requests) >= count, GATE_TIMEOUT_SECONDS)

    def stop(self) -> None:
        """막혀 있는 처리기를 풀고 서버를 닫는다. 처리기 스레드가 모두 끝난 뒤에 돌아온다."""
        self.gate.set()
        self.shutdown()
        self._thread.join()
        self.server_close()


def join_fetch_threads() -> list[threading.Thread]:
    """라이브러리의 조회 스레드가 모두 끝나기를 기다린다. 상한 안에 끝나지 않은 스레드를 돌려준다."""
    threads = [thread for thread in threading.enumerate() if thread.name == FETCH_THREAD_NAME]
    for thread in threads:
        thread.join(GATE_TIMEOUT_SECONDS)
    return [thread for thread in threads if thread.is_alive()]


def workflow_files() -> list[pathlib.Path]:
    """GitHub Actions 워크플로 파일을 이름 순으로 돌려준다. GitHub은 확장자 `.yml`과 `.yaml`을 모두 워크플로로 읽는다."""
    return sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])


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
