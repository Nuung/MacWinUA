"""Repository paths, config-reading helpers, the network guard, the fake API server, and shared constants used by several test
files."""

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
# Release schedule response saved from Chromium Dash on 2026-11-29.
DASH_FIXTURE = ROOT / "tests" / "data" / "chromiumdash-schedule-2026-11-29.json"
# Serving-release response for win64 stable saved from the Version History API on 2026-11-29.
# The top version is 159, but in the highest-numbered fraction group (156) the 158 series sums to 0.995 and the 159 series
# to 0.005.
SERVING_FIXTURE = ROOT / "tests" / "data" / "versionhistory-win64-serving-2026-11-29.json"
# Path that asks for serving releases. The fake API answers only this path.
RELEASES_PATH = "/v1/chrome/platforms/win64/channels/stable/versions/all/releases"
# Upper limit (seconds) for the fake API handler to wait for the gate to open. It keeps a test from hanging if the test never
# opens the gate.
GATE_TIMEOUT_SECONDS = 10.0
# Name the library gives the fetch thread that queries the API in the background.
FETCH_THREAD_NAME = "macwinua-fetch"
# Hangul in any Unicode block: conjoining jamo, compatibility jamo, extended jamo, syllables and halfwidth forms. The
# pattern is written with escapes so the test sources stay free of Hangul.
HANGUL = re.compile(r"[\u1100-\u11ff\u3131-\u318e\ua960-\ua97f\uac00-\ud7a3\ud7b0-\ud7ff\uffa0-\uffdc]")
# The standard library reads proxy variables under both upper-case and lower-case names.
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")


class NetworkGuardError(RuntimeError):
    """Error the network guard raises when a test tries to connect outside loopback or look up a name."""


def is_loopback_address(address: Any) -> bool:
    """Return true if the socket address has the form `(host, port, ...)` and the host is a loopback IP."""
    if not isinstance(address, tuple):
        return False
    try:
        return ipaddress.ip_address(address[0]).is_loopback
    except ValueError:
        return False


def guard_network(patch: pytest.MonkeyPatch, blocked: list[str]) -> None:
    """Set the offline variable, remove proxy variables, then block non-loopback connects and name lookups.

    `patch` remembers what was changed and restores it. Blocked attempts are appended to `blocked`.
    """
    patch.setenv("MACWINUA_OFFLINE", "1")
    patch.setenv("no_proxy", "*")
    for name in PROXY_VARIABLES:
        patch.delenv(name, raising=False)
    real_connect = socket.socket.connect

    def guarded_connect(self: socket.socket, address: Any) -> None:
        if not is_loopback_address(address):
            blocked.append(f"connect {address!r}")
            raise NetworkGuardError(f"test tried to connect to a non-loopback address: {address!r}")
        real_connect(self, address)

    patch.setattr(socket.socket, "connect", guarded_connect)
    real_getaddrinfo = socket.getaddrinfo

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if not is_loopback_address((host,)):
            blocked.append(f"name lookup {host!r}")
            raise NetworkGuardError(f"test tried to look up the name of a non-loopback host: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    patch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)


def record_http_errors(patch: pytest.MonkeyPatch) -> list[urllib.error.HTTPError]:
    """Return a list that collects, in order, the HTTP errors raised by `urllib` requests. Each error is re-raised after it is
    collected.

    It is used to check whether an error response was closed (`closed`). Since Python 3.14, an unclosed error response raises a
    ResourceWarning at garbage collection.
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
    """Response the fake API sends for one request. If `declared_length` is longer than the body, the receiver sees the response
    cut off midway.

    If `ignores_gate` is true, the response is sent at once even when the gate is closed. If `location` is given, it is sent as
    the `Location` header.
    If `chunked_without_end` is true, the body is sent as a single chunk of a chunked transfer and the connection closes without
    the final chunk.
    The receiving `http.client` reports this as `IncompleteRead`.
    """

    body: bytes
    status: int = 200
    declared_length: int | None = None
    ignores_gate: bool = False
    location: str | None = None
    chunked_without_end: bool = False


@dataclasses.dataclass(frozen=True)
class ReceivedRequest:
    """One request the fake API received. `target` is the path and query of the request line, and header names are lower-cased."""

    target: str
    headers: dict[str, str]


class _FakeApiHandler(http.server.BaseHTTPRequestHandler):
    """Record the received request on the server and send the response the server picks."""

    # Keeps the handler thread from waiting forever on a connection that never sends a request.
    timeout = GATE_TIMEOUT_SECONDS

    def do_GET(self) -> None:
        """Record the request, wait for the gate to open, then send the response."""
        assert isinstance(self.server, FakeVersionHistoryApi), "handler attached to a server that is not the fake API"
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
            # Send only the chunk size line and the body. The line break that ends the chunk and the final zero-size chunk are
            # missing.
            self.wfile.write(f"{len(response.body):x}\r\n".encode() + response.body)
        else:
            self.wfile.write(response.body)

    def log_message(self, format: str, *args: Any) -> None:
        """Turn off the default per-request log written to stderr."""


class FakeVersionHistoryApi(http.server.ThreadingHTTPServer):
    """Fake Version History API running on a free loopback port.

    It records received requests in order. For a request to the serving-release path it sends `responses` one at a time from the
    front.
    When one is left, it repeats that one. It starts with one real response from 2026-11-29. Other paths get 404.
    While `gate` is closed, the handler stops and waits before sending a response. A response with `ignores_gate` does not wait.
    """

    # Makes `server_close()` wait for handler threads to finish. No thread holding a socket outlives the test.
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
        """Address of this server. The host is written as an IP literal so the name-lookup guard does not catch it."""
        return f"http://127.0.0.1:{self.server_address[1]}"

    def receive(self, request: ReceivedRequest) -> CannedResponse:
        """Record the request and return the response to send for it."""
        with self._lock:
            self.requests.append(request)
            self._arrived.notify_all()
            if request.target.partition("?")[0] != RELEASES_PATH:
                return CannedResponse(b'{"error": {"code": 404, "status": "NOT_FOUND"}}', status=404)
            if len(self.responses) > 1:
                return self.responses.pop(0)
            return self.responses[0]

    def wait_for_requests(self, count: int) -> bool:
        """Wait until `count` requests have been received. Return false if the count is not reached within the limit."""
        with self._arrived:
            return self._arrived.wait_for(lambda: len(self.requests) >= count, GATE_TIMEOUT_SECONDS)

    def stop(self) -> None:
        """Release blocked handlers and close the server. Return after all handler threads have finished."""
        self.gate.set()
        self.shutdown()
        self._thread.join()
        self.server_close()


def join_fetch_threads() -> list[threading.Thread]:
    """Wait for all of the library's fetch threads to finish. Return the threads that did not finish within the limit."""
    threads = [thread for thread in threading.enumerate() if thread.name == FETCH_THREAD_NAME]
    for thread in threads:
        thread.join(GATE_TIMEOUT_SECONDS)
    return [thread for thread in threads if thread.is_alive()]


def workflow_files() -> list[pathlib.Path]:
    """Return the GitHub Actions workflow files in name order. GitHub reads both the `.yml` and `.yaml` extensions as
    workflows."""
    return sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])


def load_pyproject() -> dict[str, Any]:
    """Read and return pyproject.toml at the repository root."""
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def pyproject_value(pyproject: dict[str, Any], *keys: str) -> Any:
    """Return the value at the key path. If the path breaks, fail and say which entry is missing."""
    value: Any = pyproject
    for depth, key in enumerate(keys, start=1):
        assert isinstance(value, dict) and key in value, f"pyproject.toml has no {'.'.join(keys[:depth])} entry"
        value = value[key]
    return value


def python_classifier_minors(pyproject: dict[str, Any]) -> set[str]:
    """Return the Python minor versions (for example 3.11) listed in the classifiers."""
    prefix = "Programming Language :: Python :: "
    classifiers = pyproject_value(pyproject, "project", "classifiers")
    return {name.removeprefix(prefix) for name in classifiers if name.startswith(prefix + "3.")}
