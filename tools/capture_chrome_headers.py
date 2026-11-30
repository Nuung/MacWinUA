"""실제 Chrome이 최상위 탐색 요청에 보내는 헤더를 루프백 서버로 받아 적는다.

임시 프로필로 Chrome을 띄워 `http://127.0.0.1:<포트>/`를 한 번 열게 하고,
서버가 받은 요청 줄과 헤더(순서와 대소문자 그대로)를 JSON 파일로 남긴다.
Chrome은 127.0.0.1을 신뢰하는 출처로 보므로 Client Hints와 `Sec-Fetch-*`가
HTTPS와 같게 나온다.

임시 프로필을 줘도 macOS의 Chrome은 사용자 쪽의
`~/Library/Application Support/Google/Chrome/Crashpad/settings.dat`를 고친다.
사용자의 프로필 폴더는 건드리지 않는다.

쓰는 법:
    uv run python tools/capture_chrome_headers.py --out tests/data/ --mode headed
"""

import argparse
import dataclasses
import datetime
import http.server
import json
import pathlib
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import TracebackType
from typing import Any, Literal, Self

Mode = Literal["headless", "headed"]

CHROME_APP = pathlib.Path("/Applications/Google Chrome.app")
CHROME_BINARY = CHROME_APP / "Contents" / "MacOS" / "Google Chrome"
# 기록에는 실제 임시 경로 대신 이 표시를 남긴다.
PROFILE_PLACEHOLDER = "<temp profile>"
PAGE = b"<!doctype html><title>capture</title>"
# Chrome이 첫 요청을 보낼 때까지 기다리는 시간(초).
CAPTURE_TIMEOUT_SECONDS = 30.0
# 임시 프로필은 0.2초 간격으로 50번, 약 10초까지 다시 지운다.
PROFILE_REMOVAL_ATTEMPTS = 50
PROFILE_REMOVAL_INTERVAL_SECONDS = 0.2


@dataclasses.dataclass(frozen=True)
class CapturedRequest:
    """서버가 받은 요청 하나. 헤더는 받은 순서와 대소문자 그대로다."""

    request_line: str
    headers: list[tuple[str, str]]


class _RecordingHandler(http.server.BaseHTTPRequestHandler):
    """받은 요청을 서버에 넘기고 빈 쪽을 돌려준다."""

    def do_GET(self) -> None:
        """`GET /`이면 요청을 적고, 어느 경로든 같은 쪽을 돌려준다."""
        assert isinstance(self.server, RecordingServer), "handler attached to a server that is not a RecordingServer"
        if self.path == "/":
            self.server.record(CapturedRequest(self.requestline, list(self.headers.items())))
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, format: str, *args: Any) -> None:
        """요청마다 stderr에 찍는 기본 로그를 끈다."""


class RecordingServer(http.server.ThreadingHTTPServer):
    """루프백의 빈 포트에서 첫 `GET /` 요청을 받아 적는 서버."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _RecordingHandler)
        self._first: CapturedRequest | None = None
        self._lock = threading.Lock()
        self._received = threading.Event()
        # 기본 poll_interval 0.5초는 shutdown이 그만큼 기다리게 한다.
        self._thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)

    @property
    def port(self) -> int:
        """운영체제가 골라 준 포트 번호."""
        return int(self.server_address[1])

    def record(self, request: CapturedRequest) -> None:
        """첫 요청만 남긴다. 뒤에 온 요청은 버린다."""
        with self._lock:
            if self._first is None:
                self._first = request
                self._received.set()

    def wait(self, timeout: float) -> CapturedRequest | None:
        """첫 `GET /`을 기다린다. 시간 안에 오지 않으면 None을 돌려준다."""
        self._received.wait(timeout)
        with self._lock:
            return self._first

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.shutdown()
        self.server_close()
        self._thread.join()


def build_record(
    request: CapturedRequest,
    *,
    chrome_version: str,
    mode: Mode,
    arguments: list[str],
    captured_at: str,
) -> dict[str, Any]:
    """파일에 남길 기록을 만든다. 메타데이터가 앞이고 요청 줄과 헤더가 뒤다."""
    return {
        "chrome_version": chrome_version,
        "mode": mode,
        "captured_at": captured_at,
        "arguments": arguments,
        "request_line": request.request_line,
        "headers": [[name, value] for name, value in request.headers],
    }


def installed_chrome_version() -> str:
    """설치된 Chrome의 전체 버전을 앱 묶음의 Info.plist에서 읽는다."""
    with (CHROME_APP / "Contents" / "Info.plist").open("rb") as file:
        return str(plistlib.load(file)["CFBundleShortVersionString"])


def chrome_arguments(mode: Mode, profile_dir: str, url: str) -> list[str]:
    """Chrome 실행 인자를 만든다. 프로필은 늘 따로 준 디렉터리를 쓴다."""
    arguments = [
        str(CHROME_BINARY),
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        f"--user-data-dir={profile_dir}",
        # --lang은 Accept-Language를 바꾸지 않는다. 이 스위치가 바꾼다.
        "--accept-lang=en-US,en",
    ]
    if mode == "headless":
        arguments += ["--headless", "--dump-dom"]
    else:
        arguments += ["--new-window"]
    return [*arguments, url]


def stop(process: subprocess.Popen[bytes]) -> None:
    """이 도구가 띄운 Chrome만 끝낸다. 10초 안에 끝나지 않으면 강제로 끝낸다."""
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def remove_profile(profile_dir: pathlib.Path) -> None:
    """임시 프로필을 지운다. 지워지지 않으면 간격을 두고 다시 지운다.

    Chrome 본 프로세스가 끝난 뒤에도 하위 프로세스가 프로필에 파일을 써서
    한 번에 지워지지 않을 때가 있다. 끝내 지우지 못하면 남은 경로를 stderr에 알린다.
    """
    for attempt in range(PROFILE_REMOVAL_ATTEMPTS):
        if attempt:
            time.sleep(PROFILE_REMOVAL_INTERVAL_SECONDS)
        shutil.rmtree(profile_dir, ignore_errors=True)
        if not profile_dir.exists():
            return
    print(f"Could not remove the temporary profile: {profile_dir}", file=sys.stderr)


def capture(mode: Mode) -> dict[str, Any]:
    """임시 프로필의 Chrome으로 루프백 서버를 한 번 열어 요청을 받아 적는다."""
    with RecordingServer() as server:
        url = f"http://127.0.0.1:{server.port}/"
        profile_dir = pathlib.Path(tempfile.mkdtemp(prefix="macwinua-chrome-"))
        try:
            process = subprocess.Popen(
                chrome_arguments(mode, str(profile_dir), url),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                request = server.wait(CAPTURE_TIMEOUT_SECONDS)
            finally:
                stop(process)
        finally:
            remove_profile(profile_dir)
    if request is None:
        raise SystemExit(f"Did not receive a request from Chrome within {CAPTURE_TIMEOUT_SECONDS:g} seconds")
    return build_record(
        request,
        chrome_version=installed_chrome_version(),
        mode=mode,
        arguments=chrome_arguments(mode, PROFILE_PLACEHOLDER, url),
        captured_at=datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
    )


def main() -> int:
    """명령줄 인자를 읽어 캡처하고 결과 파일 경로를 알린다."""
    parser = argparse.ArgumentParser(description="Record the request headers that real Chrome sends to a loopback server.")
    parser.add_argument("--out", type=pathlib.Path, required=True, help="directory for the result JSON")
    parser.add_argument("--mode", choices=["headless", "headed"], required=True, help="how to launch Chrome")
    options = parser.parse_args()

    record = capture(options.mode)
    options.out.mkdir(parents=True, exist_ok=True)
    path = options.out / f"chrome-{record['chrome_version']}-mac-{record['mode']}-http.json"
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Recorded: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
