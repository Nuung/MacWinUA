"""Record the headers real Chrome sends on a top-level navigation request, using a loopback server.

Launch Chrome with a temporary profile, open `http://127.0.0.1:<port>/` once,
and save the request line and headers the server received (order and case kept) to a JSON file.
Chrome treats 127.0.0.1 as a trustworthy origin, so Client Hints and `Sec-Fetch-*`
come out the same as over HTTPS.

Even with a temporary profile, Chrome on macOS rewrites the user-level
`~/Library/Application Support/Google/Chrome/Crashpad/settings.dat`.
It does not touch the user's profile folder.

Usage:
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
# The record keeps this marker instead of the real temporary path.
PROFILE_PLACEHOLDER = "<temp profile>"
PAGE = b"<!doctype html><title>capture</title>"
# Seconds to wait for Chrome to send its first request.
CAPTURE_TIMEOUT_SECONDS = 30.0
# Retry removing the temporary profile 50 times at 0.2 second intervals, about 10 seconds in all.
PROFILE_REMOVAL_ATTEMPTS = 50
PROFILE_REMOVAL_INTERVAL_SECONDS = 0.2


@dataclasses.dataclass(frozen=True)
class CapturedRequest:
    """One request the server received. The headers keep the received order and case."""

    request_line: str
    headers: list[tuple[str, str]]


class _RecordingHandler(http.server.BaseHTTPRequestHandler):
    """Hand the received request to the server and answer with an empty page."""

    def do_GET(self) -> None:
        """Record the request if it is `GET /`, and answer every path with the same page."""
        assert isinstance(self.server, RecordingServer), "handler attached to a server that is not a RecordingServer"
        if self.path == "/":
            self.server.record(CapturedRequest(self.requestline, list(self.headers.items())))
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, format: str, *args: Any) -> None:
        """Turn off the default per-request log on stderr."""


class RecordingServer(http.server.ThreadingHTTPServer):
    """A server that records the first `GET /` request on a free loopback port."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _RecordingHandler)
        self._first: CapturedRequest | None = None
        self._lock = threading.Lock()
        self._received = threading.Event()
        # The default poll_interval of 0.5 seconds makes shutdown wait that long.
        self._thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)

    @property
    def port(self) -> int:
        """Return the port number the operating system picked."""
        return int(self.server_address[1])

    def record(self, request: CapturedRequest) -> None:
        """Keep only the first request and drop later ones."""
        with self._lock:
            if self._first is None:
                self._first = request
                self._received.set()

    def wait(self, timeout: float) -> CapturedRequest | None:
        """Wait for the first `GET /`. Return None if it does not arrive in time."""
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
    """Build the record to save. The metadata comes first, then the request line and headers."""
    return {
        "chrome_version": chrome_version,
        "mode": mode,
        "captured_at": captured_at,
        "arguments": arguments,
        "request_line": request.request_line,
        "headers": [[name, value] for name, value in request.headers],
    }


def installed_chrome_version() -> str:
    """Read the full version of the installed Chrome from the app bundle's Info.plist."""
    with (CHROME_APP / "Contents" / "Info.plist").open("rb") as file:
        return str(plistlib.load(file)["CFBundleShortVersionString"])


def chrome_arguments(mode: Mode, profile_dir: str, url: str) -> list[str]:
    """Build the Chrome launch arguments. The profile is always the separately given directory."""
    arguments = [
        str(CHROME_BINARY),
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        f"--user-data-dir={profile_dir}",
        # --lang does not change Accept-Language. This switch does.
        "--accept-lang=en-US,en",
    ]
    if mode == "headless":
        arguments += ["--headless", "--dump-dom"]
    else:
        arguments += ["--new-window"]
    return [*arguments, url]


def stop(process: subprocess.Popen[bytes]) -> None:
    """Stop only the Chrome this tool launched. Kill it if it does not exit within 10 seconds."""
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def remove_profile(profile_dir: pathlib.Path) -> None:
    """Remove the temporary profile. If removal fails, retry at intervals.

    Child processes can still write files into the profile after the main Chrome process exits,
    so one removal sometimes does not finish. If it never succeeds, report the remaining path on stderr.
    """
    for attempt in range(PROFILE_REMOVAL_ATTEMPTS):
        if attempt:
            time.sleep(PROFILE_REMOVAL_INTERVAL_SECONDS)
        shutil.rmtree(profile_dir, ignore_errors=True)
        if not profile_dir.exists():
            return
    print(f"Could not remove the temporary profile: {profile_dir}", file=sys.stderr)


def capture(mode: Mode) -> dict[str, Any]:
    """Open the loopback server once with Chrome on a temporary profile and record the request."""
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
    """Read the command-line arguments, capture, and report the result file path."""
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
