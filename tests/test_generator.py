"""Call HeaderGenerator the way users do and check that the output matches real Chrome."""

import datetime
import inspect
import json
import logging
import os
import pathlib
import signal
import stat
import subprocess
import sys
import threading
import time
import types
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any, Self

import pytest

from macwinua import _adapters, _chrome, _generator
from tests._support import (
    DASH_FIXTURE,
    FETCH_THREAD_NAME,
    ROOT,
    SERVING_FIXTURE,
    CannedResponse,
    FakeVersionHistoryApi,
    join_fetch_threads,
    load_pyproject,
    pyproject_value,
    record_http_errors,
)
from tools import update_release_data

CAPTURE_DIR = ROOT / "tests" / "data"
# Headers that Chrome 158 on this Mac sent for a top-level navigation with a visible window.
HEADED_CAPTURE = CAPTURE_DIR / "chrome-158.0.8127.89-mac-headed-http.json"
# Name pattern of the captures used for header comparison: headers that Chrome with a window sent over HTTP/1.1 (`http`)
# or over HTTP/2 to a Google host (`h2`).
# Headless captures are not used as expected values because their UA product token is `HeadlessChrome` (see
# "Differences caused by headless" in the defect ledger).
HEADED_CAPTURE_PATTERN = "chrome-*-mac-headed-{protocol}.json"
# Headers Chrome adds only for Google hosts. A navigation to any other host lacks them, so the comparison leaves them out.
GOOGLE_HOST_ONLY_HEADERS = frozenset(
    {
        "sec-ch-ua-arch",
        "sec-ch-ua-platform-version",
        "sec-ch-ua-model",
        "sec-ch-ua-bitness",
        "sec-ch-ua-wow64",
        "sec-ch-ua-full-version-list",
        "x-browser-channel",
        "x-browser-year",
        "x-browser-validation",
        "x-browser-copyright",
        "x-sec-ch-ua-not-a-border",
    }
)
# These named headers are the only differences allowed when comparing against the two captures. The first two exist only
# on HTTP/1.1 connections, and the last one only on HTTP/2.
HTTP1_ONLY_HEADERS = frozenset({"Host", "Connection"})
HTTP2_ONLY_HEADERS = frozenset({"Priority"})
# Built by hand from the Chromium source UA template, the reduced product token, and the unified platform token.
MAC_USER_AGENT_158 = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
WIN_USER_AGENT_158 = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)


MAC_USER_AGENT_157 = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
)
# API response with a wrong field type: text where the fraction goes.
WRONG_FIELD_TYPE_BODY = json.dumps(
    {
        "releases": [{"version": "158.0.8127.37", "fraction": "half", "fractionGroup": "156", "pinnable": False}],
        "nextPageToken": "",
    }
).encode()
# API response with a number where the next page token goes.
WRONG_TOKEN_TYPE_BODY = json.dumps(
    {
        "releases": [{"version": "158.0.8127.37", "fraction": 1, "fractionGroup": "156", "pinnable": False}],
        "nextPageToken": 7,
    }
).encode()
SERVING_BODY = SERVING_FIXTURE.read_bytes()
# Upper bound (seconds) for waiting on threads a test started. If the library hangs, the test fails here instead of hanging.
JOIN_TIMEOUT_SECONDS = 5.0
# A readable response followed by 1 MiB of spaces: the content is fine, but the size is over the limit.
TOO_LARGE_BODY = SERVING_BODY + b" " * (1024 * 1024)
# A body of 100,000 opening brackets in a row. The fetch refuses it for nesting too deep before the JSON parser reads it.
DEEPLY_NESTED_BODY = b"[" * 100_000
# In a new process, point the API at a loopback socket that accepts requests and never answers, make an online call, and
# exit. The socket timeout is long, so if the fetch thread blocks process exit, the process takes a long time to end.
# The argument is the cache directory. It prints the UA from the call, then the first word of the request that reached
# the socket.
HUNG_API_PROBE = """
import socket
import sys

from macwinua import _adapters, _generator

listener = socket.socket()
listener.bind(("127.0.0.1", 0))
listener.listen()
listener.settimeout(5.0)
_adapters.API_BASE_URL = f"http://127.0.0.1:{listener.getsockname()[1]}"
_adapters._SOCKET_TIMEOUT_SECONDS = 60.0
_adapters._FETCH_DEADLINE_SECONDS = 0
print(_generator.HeaderGenerator(cache_dir=sys.argv[1]).user_agent("mac"))
connection, _ = listener.accept()
print(connection.recv(1024).split(b" ")[0].decode())
"""
# In a new process with 1 MiB thread stacks, serve an API response nested 400,000 levels deep (under the 1 MiB body limit) from
# loopback, make an online call, and print the UA. Python's official Alpine images build with this thread stack size.
# The argument is the cache directory.
NESTED_API_PROBE = """
import http.server
import sys
import threading

from macwinua import _adapters, _generator

threading.stack_size(1024 * 1024)
body = b'{"releases": ' + b"[" * 400_000 + b"]" * 400_000 + b"}"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
_adapters.API_BASE_URL = f"http://127.0.0.1:{server.server_address[1]}"
print(_generator.HeaderGenerator(cache_dir=sys.argv[1]).user_agent("mac"))
"""
# In a new process, stop the fetch thread from starting, then call the default `ua`. On the first log record, a DEBUG
# log handler calls the same `ua` once in the same thread and once more in another thread, and waits for that thread to
# end. Before that call it raises the log level, so the log record from the other thread's call is not blocked on the
# handler lock this handler holds.
# It prints the UAs from the three calls in the order they finished. The two calls from the handler finish first.
LOG_REENTRY_PROBE = """
import logging
import threading

from macwinua import ua

real_start = threading.Thread.start


def refuse_fetch_thread(self):
    if self.name == "macwinua-fetch":
        raise RuntimeError("can't start new thread")
    real_start(self)


class CallAgain(logging.Handler):
    def emit(self, record):
        if not called_again:
            called_again.append(record.getMessage())
            print(ua.user_agent("win"))
            logger.setLevel(logging.INFO)
            other = threading.Thread(target=lambda: print(ua.user_agent("win")))
            other.start()
            other.join()


called_again = []
threading.Thread.start = refuse_fetch_thread
logger = logging.getLogger("macwinua")
logger.setLevel(logging.DEBUG)
logger.addHandler(CallAgain())
print(ua.user_agent("mac"))
"""
# In a new process, point the API at a closed loopback port and call once so the first fetch fails, then call the
# generator, now in backoff, over and over for 2 seconds.
# Meanwhile a signal arrives every 0.5 milliseconds, and its handler calls the same generator again. Most calls pass
# through the lock, so repeating them widens the window.
# The signal handler also runs while a call waits for the lock, so when a handler call overlaps another one, the
# overlapping one does nothing.
# The argument is the cache directory. It prints the number of main loop calls and the number of handler calls.
SIGNAL_REENTRY_PROBE = """
import signal
import socket
import sys
import time

from macwinua import _adapters, _generator

closed = socket.socket()
closed.bind(("127.0.0.1", 0))
_adapters.API_BASE_URL = f"http://127.0.0.1:{closed.getsockname()[1]}"
closed.close()
generator = _generator.HeaderGenerator(cache_dir=sys.argv[1])
generator.user_agent("mac")
handled = []
busy = []


def call_again(signum, frame):
    if not busy:
        busy.append(signum)
        handled.append(generator.user_agent("win"))
        busy.clear()


signal.signal(signal.SIGALRM, call_again)
signal.setitimer(signal.ITIMER_REAL, 0.0005, 0.0005)
calls = 0
give_up_at = time.monotonic() + 2.0
while time.monotonic() < give_up_at:
    generator.user_agent("mac")
    calls += 1
signal.setitimer(signal.ITIMER_REAL, 0)
print(calls, len(handled))
"""
# Upper bound (seconds) for waiting on a probe run in a new process. Past it, the probe counts as hung.
PROBE_TIMEOUT_SECONDS = 10.0


def run_probe(program: str, *arguments: str, stuck: str) -> subprocess.CompletedProcess[str]:
    """Run a probe program in a new process and return the result. Environment variables pass through as the test set them.

    If it does not finish within the bound, end the process and fail the test, naming `stuck`. A hung probe never hangs the
    test runner.
    """
    try:
        return subprocess.run(
            [sys.executable, "-B", "-c", program, *arguments],
            cwd=ROOT,
            env=dict(os.environ),
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"did not finish within {PROBE_TIMEOUT_SECONDS} seconds: {stuck}")


def serving_body(major: int) -> bytes:
    """Build an API response body saying that one major is serving to all users."""
    release = {"version": f"{major}.0.1.1", "fraction": 1, "fractionGroup": "1", "pinnable": False}
    return json.dumps({"releases": [release], "nextPageToken": ""}).encode()


# The instant the cache tests pin as "now". It is pinned separately from the date that decides the major.
CACHE_NOW = datetime.datetime(2026, 11, 20, 12, 0, tzinfo=datetime.UTC)
CACHE_FILE_NAME = "chrome-stable-major.json"


def cache_body(major: Any, fetched_at: Any, schema: Any = 1) -> bytes:
    """Build cache file content holding a major and the time it was fetched. The time is a UTC ISO 8601 string."""
    return json.dumps({"schema": schema, "major": major, "fetched_at": fetched_at}).encode()


# An instant that is the evening of 2026-11-29 in UTC and already the early morning of 11-30 in Korea.
FROZEN_INSTANT = datetime.datetime(2026, 11, 29, 18, 0, tzinfo=datetime.UTC)
KOREA_TIME = datetime.timezone(datetime.timedelta(hours=9))


class KoreaClock(datetime.datetime):
    """Clock frozen at `FROZEN_INSTANT` on a computer in the Korean time zone. Without a time zone, it returns local time."""

    @classmethod
    def now(cls, tz: datetime.tzinfo | None = None) -> Self:
        local = FROZEN_INSTANT.astimezone(tz or KOREA_TIME)
        return cls(local.year, local.month, local.day, local.hour, tzinfo=tz)


class KoreaCalendar(datetime.date):
    """Calendar that returns the local date of the same instant."""

    @classmethod
    def today(cls) -> Self:
        local = FROZEN_INSTANT.astimezone(KOREA_TIME)
        return cls(local.year, local.month, local.day)


def assert_value_error(error: BaseException) -> None:
    """Check that an error reporting a bad argument can also be caught as a `ValueError` and names that argument."""
    assert isinstance(error, ValueError), f"error is not a ValueError: {type(error).__mro__}"
    named = [name for name in ("platform", "version", "extra_headers", "cache_ttl", "cache_dir") if name in str(error)]
    assert named, f"the error message does not name the bad argument: {error}"


def pin_schedule_and_date(monkeypatch: pytest.MonkeyPatch, today: datetime.date) -> None:
    """Pin the schedule and the date.

    The schedule is built from the Dash fixture in the repository instead of the built-in data. Its fetch date is 2026-11-29.
    """
    payload = json.loads(DASH_FIXTURE.read_text(encoding="utf-8"))
    schedule = _chrome.ReleaseSchedule(tuple(update_release_data.extract_schedule(payload)), datetime.date(2026, 11, 29))
    monkeypatch.setattr(_generator, "_SCHEDULE", schedule)
    monkeypatch.setattr(_generator, "_today", lambda: today)


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        pytest.param("mac", MAC_USER_AGENT_158, id="mac"),
        pytest.param("win", WIN_USER_AGENT_158, id="win"),
    ],
)
def test_r002_generator_user_agent_matches_chromium_source(
    platform: _chrome.Platform, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-002: The UA uses the Chromium source template and the unified platform token. The dominant major on 2026-11-29 is 158."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))

    user_agent = _generator.HeaderGenerator(offline=True).user_agent(platform)

    assert user_agent == expected, f"{platform} UA differs from the value built from the Chromium source: {user_agent}"


def test_r003_generator_sec_ch_ua_matches_captured_chrome(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-003: `sec-ch-ua` matches, character for character, the value that real Chrome of the same major sent."""
    captured = dict(json.loads(HEADED_CAPTURE.read_text(encoding="utf-8"))["headers"])
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))

    headers = _generator.HeaderGenerator(offline=True).get_headers("mac")

    assert headers["sec-ch-ua"] == captured["sec-ch-ua"], f"sec-ch-ua differs from the Chrome 158 capture: {headers['sec-ch-ua']}"


# R-042: Before the fix, the test was tied to the two 158 captures and the date 2026-11-29, so it never compared newly
# taken captures.
@pytest.mark.parametrize(
    ("capture", "protocol"),
    [
        pytest.param(path, protocol, id=path.name)
        for protocol in ("http", "h2")
        for path in sorted(CAPTURE_DIR.glob(HEADED_CAPTURE_PATTERN.format(protocol=protocol)))
    ],
)
def test_r004_r033_generator_headers_match_chrome_capture(
    capture: pathlib.Path, protocol: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-004, R-033: The set, order, and values of the headers match what real Chrome sent for a top-level navigation.

    For each capture in the repository, today is set to the UTC date of the capture and `version` to the major of the
    capturing Chrome. The set, order, and values are compared with the HTTP/2 captures, and the name casing with the
    HTTP/1.1 captures. All captures were taken with `--accept-lang=en-US,en`, so `Accept-Language` is compared as is too.
    """
    record = json.loads(capture.read_text(encoding="utf-8"))
    major = int(record["chrome_version"].split(".")[0])
    captured_on = datetime.datetime.fromisoformat(record["captured_at"]).astimezone(datetime.UTC).date()
    pin_schedule_and_date(monkeypatch, captured_on)
    # For a capture taken right after a new major's stable date, the schedule still gives the old major because of the lag.
    # Today moves forward to the day that major becomes dominant (the lag is a few days, so 30 days is plenty).
    for _ in range(30):
        if _generator._SCHEDULE.current_major(captured_on) >= major:
            break
        captured_on += datetime.timedelta(days=1)
    pin_schedule_and_date(monkeypatch, captured_on)

    headers = _generator.HeaderGenerator(offline=True).get_headers("mac", version=major)

    if protocol == "h2":
        # HTTP/2 names are all lowercase. Pseudo-headers starting with `:` stand for the request line, so they are left out.
        sent_over_h2 = [
            (name, value)
            for name, value in record["headers"]
            if not name.startswith(":") and name not in GOOGLE_HOST_ONLY_HEADERS
        ]
        assert len(sent_over_h2) == 13, f"HTTP/2 capture does not have 13 headers to compare: {len(sent_over_h2)}"
        lowered = [(name.lower(), value) for name, value in headers.items()]
        assert lowered == sent_over_h2, f"header set, order, or values differ from the HTTP/2 capture: {lowered}"
    else:
        sent_over_http1 = [(name, value) for name, value in record["headers"] if name not in HTTP1_ONLY_HEADERS]
        cased = [(name, value) for name, value in headers.items() if name not in HTTP2_ONLY_HEADERS]
        assert cased == sent_over_http1, f"name casing or values differ from the HTTP/1.1 capture: {cased}"


@pytest.mark.parametrize("platform", ["mac", "win"])
def test_r034_generator_never_emits_empty_header(platform: _chrome.Platform, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-034: No platform or major ever produces a header with an empty name or value. Checked for three consecutive majors."""
    generator = _generator.HeaderGenerator(offline=True)
    # Each date is 7, 12, and 12 days after 157, 158, and 159 became stable. More than six days have passed and the next
    # major is not out yet, so that major is dominant.
    for today, major in [
        (datetime.date(2026, 11, 10), 157),
        (datetime.date(2026, 11, 29), 158),
        (datetime.date(2026, 12, 20), 159),
    ]:
        pin_schedule_and_date(monkeypatch, today)

        headers = generator.get_headers(platform)

        assert f"Chrome/{major}.0.0.0" in headers["User-Agent"], (
            f"major for {today} differs (expected {major}): {headers['User-Agent']}"
        )
        empty = [name for name, value in headers.items() if not name.strip() or not value.strip()]
        assert not empty, f"{platform} {major} has headers with an empty name or value: {empty}"


def test_generator_windows_headers_differ_only_in_ua_and_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows headers have the same names and order as mac, and only the `User-Agent` and `sec-ch-ua-platform` values differ.

    `"Windows"` is the value in the Chromium source (`GetPlatformForUAMetadata`).
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    mac = generator.get_headers("mac")
    win = generator.get_headers("win")

    assert list(win) == list(mac), f"Windows header names or order differ from mac: {list(win)}"
    differing = {name: win[name] for name in win if win[name] != mac[name]}
    assert differing == {"sec-ch-ua-platform": '"Windows"', "User-Agent": WIN_USER_AGENT_158}, (
        f"Windows headers with values different from mac are not just the platform name and the UA: {differing}"
    )


def test_get_headers_result_can_be_mutated_without_affecting_next_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """Changing or deleting returned headers leaves the next call's result as it was. Each call returns a new dict."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    first = generator.get_headers("mac")
    first["User-Agent"] = "changed value"
    del first["Priority"]
    first["X-Added"] = "1"
    second = generator.get_headers("mac")

    assert second is not first, "the two calls returned the same dict object"
    assert second["User-Agent"] == MAC_USER_AGENT_158, (
        f"a value written to the earlier result shows up in the next call: {second['User-Agent']}"
    )
    assert second.get("Priority") == "u=0, i", (
        f"a header deleted from the earlier result changed in the next call: {second.get('Priority')}"
    )
    assert "X-Added" not in second, "a header added to the earlier result shows up in the next call"


def test_r029_generator_extra_headers_replace_case_insensitively(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-029: Extra headers are merged with names compared case-insensitively.

    A header with the same name is replaced in place by the name and value the user gave, so one header remains, and a new
    name goes at the end.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    headers = generator.get_headers("mac", extra_headers={"X-Request-Id": "abc", "accept-encoding": "gzip, deflate"})

    assert list(headers) == [
        "sec-ch-ua",
        "sec-ch-ua-mobile",
        "sec-ch-ua-platform",
        "Upgrade-Insecure-Requests",
        "User-Agent",
        "Accept",
        "Sec-Fetch-Site",
        "Sec-Fetch-Mode",
        "Sec-Fetch-User",
        "Sec-Fetch-Dest",
        "accept-encoding",
        "Accept-Language",
        "Priority",
        "X-Request-Id",
    ], f"the overridden header is not one header in place, or the new header is not at the end: {list(headers)}"
    assert headers["accept-encoding"] == "gzip, deflate", f"value is not the override: {headers['accept-encoding']}"
    assert headers["X-Request-Id"] == "abc", f"value of the new header differs: {headers['X-Request-Id']}"
    assert headers["User-Agent"] == MAC_USER_AGENT_158, f"a header that was not overridden changed: {headers['User-Agent']}"


@pytest.mark.parametrize(
    "blank",
    [
        pytest.param("", id="empty"),
        pytest.param("  ", id="spaces"),
        pytest.param("\t", id="tab"),
    ],
)
def test_generator_extra_header_with_empty_value_removes_it(blank: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """An extra header whose value is empty or only whitespace removes the header with that name.

    A header with such a value is not emitted even under a new name.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    headers = generator.get_headers("mac", extra_headers={"priority": blank, "X-Empty": blank, "sec-fetch-user": blank})

    assert list(headers) == [
        "sec-ch-ua",
        "sec-ch-ua-mobile",
        "sec-ch-ua-platform",
        "Upgrade-Insecure-Requests",
        "User-Agent",
        "Accept",
        "Sec-Fetch-Site",
        "Sec-Fetch-Mode",
        "Sec-Fetch-Dest",
        "Accept-Encoding",
        "Accept-Language",
    ], f"headers given an empty or whitespace-only value were not removed, or other headers changed: {list(headers)}"


@pytest.mark.parametrize(
    "extra_headers",
    [
        pytest.param([("X-Request-Id", "abc")], id="not-mapping"),
        # An empty value that reads as false is still rejected when it is not a mapping. Only `None` counts as not given.
        pytest.param([], id="empty-not-mapping"),
        pytest.param({1: "abc"}, id="non-str-name"),
        pytest.param({"X-Request-Id": 1}, id="non-str-value"),
        pytest.param({"": "abc"}, id="empty-name"),
        pytest.param({" \t": "abc"}, id="blank-name"),
    ],
)
def test_generator_rejects_malformed_extra_headers(extra_headers: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Extra headers must be a mapping of string names to string values.

    A value that is not a mapping, a name or value that is not a string, or an empty name is rejected.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    with pytest.raises(_chrome.UAError) as caught:
        generator.get_headers("mac", extra_headers=extra_headers)

    assert_value_error(caught.value)
    assert "extra_headers" in str(caught.value), f"error does not name the bad argument: {caught.value}"


@pytest.mark.parametrize(
    "extra_headers",
    [
        pytest.param({"X-Request-Id\r\nX-Injected": "abc"}, id="name-cr-lf"),
        pytest.param({"X-Request-Id\nX-Injected": "abc"}, id="name-lf"),
        pytest.param({"X-Request-Id\rX-Injected": "abc"}, id="name-cr"),
        pytest.param({"X-Request-Id\0": "abc"}, id="name-nul"),
        pytest.param({"X-Request-Id": "abc\r\nX-Injected: 1"}, id="value-cr-lf"),
        pytest.param({"X-Request-Id": "abc\nX-Injected: 1"}, id="value-lf"),
        pytest.param({"X-Request-Id": "abc\rX-Injected: 1"}, id="value-cr"),
        pytest.param({"X-Request-Id": "abc\0"}, id="value-nul"),
        # A value that is only a line break is rejected. It does not count as a whitespace value that removes the header.
        pytest.param({"Priority": "\n"}, id="value-only-lf"),
    ],
)
def test_generator_rejects_extra_header_with_line_break(extra_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    """An extra header whose name or value has a line break (CR, LF) or a NUL character is rejected.

    Passed through as is, it could slip a header line the user never meant into the request, depending on the HTTP library.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    with pytest.raises(_chrome.UAError) as caught:
        generator.get_headers("mac", extra_headers=extra_headers)

    assert_value_error(caught.value)
    assert "extra_headers" in str(caught.value), f"error does not name the bad argument: {caught.value}"
    assert "line break" in str(caught.value), f"error does not say a line break is the cause: {caught.value}"


@pytest.mark.parametrize(
    "extra_headers",
    [
        pytest.param({"X-Request-Id:": "abc"}, id="name-colon"),
        pytest.param({"X Request Id": "abc"}, id="name-space"),
        pytest.param({"X(Request)Id": "abc"}, id="name-delimiter"),
        pytest.param({"X-Request-Id\x0b": "abc"}, id="name-vertical-tab"),
        pytest.param({"X-Request-Id\x0c": "abc"}, id="name-form-feed"),
        pytest.param({"X-Request-Id\x7f": "abc"}, id="name-delete"),
        # A token is ASCII only. A check that accepts any letter or digit would let Hangul letters through.
        pytest.param({"X-\uc694\uccad": "abc"}, id="name-non-ascii"),
        pytest.param({"X-Request-Id": "abc\x0bdef"}, id="value-vertical-tab"),
        pytest.param({"X-Request-Id": "abc\x0cdef"}, id="value-form-feed"),
        pytest.param({"X-Request-Id": "abc\x1bdef"}, id="value-escape"),
        pytest.param({"X-Request-Id": "abc\x7f"}, id="value-delete"),
    ],
)
def test_generator_rejects_extra_header_with_non_token_name_or_control_character_in_value(
    extra_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An extra header name accepts only HTTP token characters, and a value must have no control character but the tab.

    A colon or space in a name makes the receiver split the header line differently, and receivers read control characters
    in different ways.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    with pytest.raises(_chrome.UAError) as caught:
        generator.get_headers("mac", extra_headers=extra_headers)

    assert_value_error(caught.value)
    assert "extra_headers" in str(caught.value), f"error does not name the bad argument: {caught.value}"


class ChangingHeaders(Mapping[str, str]):
    """Extra header mapping that gives a clean value on the first read and a value with a line break after that.

    It exposes any difference between the checked value and the emitted value.
    """

    def __init__(self) -> None:
        self.reads = 0

    def __getitem__(self, name: str) -> str:
        if name != "X-Request-Id":
            raise KeyError(name)
        self.reads += 1
        return "abc" if self.reads == 1 else "abc\r\nX-Injected: 1"

    def __iter__(self) -> Iterator[str]:
        return iter(["X-Request-Id"])

    def __len__(self) -> int:
        return 1


def test_generator_emits_the_extra_header_values_it_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Extra headers are read once, and the values read are checked and used as is.

    A value changed after the check never goes out as a header.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    headers = generator.get_headers("mac", extra_headers=ChangingHeaders())

    assert headers.get("X-Request-Id") == "abc", (
        f"emitted a value read again instead of the checked value: {headers.get('X-Request-Id')!r}"
    )


def test_generator_accepts_extra_header_with_every_token_character_and_tab_in_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every token character, punctuation included, is allowed in a name, and tabs and spaces in a value are kept as is.

    The fifteen punctuation characters in the name come from the `tchar` definition in RFC 9110.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)
    name = "!#$%&'*+-.^_`|~09AZaz"

    headers = generator.get_headers("mac", extra_headers={name: "a\tb c"})

    assert headers.get(name) == "a\tb c", f"a name of token characters and a value with a tab were not emitted as is: {headers}"


@pytest.mark.parametrize(
    ("today", "major"),
    [
        # Dates inside the sample. The expected value is the major that was actually dominant that day (from the rollout
        # fraction history of the Version History API).
        pytest.param(datetime.date(2026, 9, 28), 154, id="2026-09-28"),
        pytest.param(datetime.date(2026, 10, 22), 155, id="2026-10-22"),
        pytest.param(datetime.date(2026, 10, 26), 156, id="2026-10-26"),
        pytest.param(datetime.date(2026, 11, 20), 157, id="2026-11-20"),
        pytest.param(datetime.date(2026, 11, 24), 158, id="2026-11-24"),
        pytest.param(datetime.date(2026, 11, 29), 158, id="2026-11-29"),
        # Dates outside the sample. The expected value is the last major in the Dash schedule that became stable at least
        # six days earlier, found by hand. At year end the gaps grow to 3 and 4 weeks: 159 becomes stable on 12-08, 160 on
        # 01-05, and 161 on 01-19.
        pytest.param(datetime.date(2027, 1, 6), 159, id="2027-01-06"),
        pytest.param(datetime.date(2027, 1, 20), 160, id="2027-01-20"),
    ],
)
def test_r001_r032_generator_default_major_follows_schedule(
    today: datetime.date, major: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-001, R-032: Without a version, the major decided from the release schedule and today's date is used.

    It follows the schedule (no stale fixed list, no four-week cadence arithmetic) and subtracts the lag between becoming
    stable and becoming dominant.
    """
    pin_schedule_and_date(monkeypatch, today)

    user_agent = _generator.HeaderGenerator(offline=True).user_agent("mac")

    expected = MAC_USER_AGENT_158.replace("Chrome/158.0.0.0", f"Chrome/{major}.0.0.0")
    assert user_agent == expected, f"default major for {today} differs (expected {major}): {user_agent}"


@pytest.mark.usefixtures("online")
def test_r022_generator_ignores_early_stable_major(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-022: Online, the major with the largest rollout fraction is used.

    An early stable major released to very few users is not taken as the current one. The fake API returns the real
    response of 2026-11-29: the top version is 159, but the fractions of the 158 releases add up to 0.995.
    The date is pinned to 2026-11-20, when the schedule estimate is 157, so 158 can only have come from the API.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert fake_api.requests, "online, but did not fetch from the API"
    assert user_agent == MAC_USER_AGENT_158, (
        f"result is not 158, the largest rollout fraction (the estimate is 157, the early stable is 159): {user_agent}"
    )


@pytest.mark.usefixtures("online")
def test_r013_generator_queries_win64_stable_serving_releases(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-013: The API is asked only for serving releases of the win64 stable channel.

    The platform is win64 because the Windows UA the library produces is `Win64; x64`, and `endtime=none` selects only
    releases still serving. The fake API returns 404 for any other path, so asking anywhere else does not give 158.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))

    user_agent = _generator.HeaderGenerator().user_agent("win")

    targets = [request.target for request in fake_api.requests]
    assert targets == ["/v1/chrome/platforms/win64/channels/stable/versions/all/releases?filter=endtime=none&pageSize=100"], (
        f"path or query of the API request differs: {targets}"
    )
    assert user_agent == WIN_USER_AGENT_158, f"UA is not for major 158 decided from that response: {user_agent}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    "response",
    [
        pytest.param(CannedResponse(b'{"error": {"code": 404, "status": "NOT_FOUND"}}', status=404), id="http-404"),
        pytest.param(CannedResponse(b'{"error": {"code": 500, "status": "INTERNAL"}}', status=500), id="http-500"),
        pytest.param(CannedResponse(b"<html>under maintenance</html>"), id="not-json"),
        pytest.param(CannedResponse(b"[]"), id="json-list"),
        pytest.param(CannedResponse(b"{}"), id="json-without-releases"),
        pytest.param(CannedResponse(WRONG_FIELD_TYPE_BODY), id="wrong-field-type"),
        pytest.param(CannedResponse(WRONG_TOKEN_TYPE_BODY), id="wrong-token-type"),
        # Sends only half the body and closes the connection. The declared length is that of the full body.
        pytest.param(
            CannedResponse(SERVING_BODY[: len(SERVING_BODY) // 2], declared_length=len(SERVING_BODY)), id="cut-mid-response"
        ),
        pytest.param(CannedResponse(TOO_LARGE_BODY), id="too-large"),
        pytest.param(CannedResponse(DEEPLY_NESTED_BODY), id="deeply-nested"),
        # R-117: the response is read only as UTF-8. A usable response with a byte that is not UTF-8 and the same response in
        # UTF-16, which the JSON parser could read from bytes, both count as unreadable.
        pytest.param(CannedResponse(serving_body(158)[:-1] + b', "note": "\xff"}'), id="not-utf8"),
        pytest.param(CannedResponse(serving_body(158).decode().encode("utf-16")), id="utf-16"),
        # A major with 4001 digits makes the UA longer than 4,000 characters. The major accepts only 1 through 9999.
        pytest.param(CannedResponse(serving_body(10**4000)), id="major-with-4001-digits"),
        pytest.param(CannedResponse(serving_body(0)), id="major-zero"),
    ],
)
def test_r023_r028_generator_never_raises_or_logs_above_debug_on_bad_api(
    response: CannedResponse,
    fake_api: FakeVersionHistoryApi,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R-023, R-028: When the API fails or sends an unreadable response, no exception leaks and the schedule estimate is used.

    The reason for the failure goes only to a DEBUG log. At WARNING or above, it would print to the stderr of users who did
    not configure logging.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [response]
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert fake_api.requests, "did not fetch from the API, so the error path was not taken"
    assert user_agent == MAC_USER_AGENT_157, (
        f"result is not the 2026-11-20 schedule estimate 157 when the API response is unusable: {user_agent}"
    )
    explained = [message for message in caplog.messages if "API" in message]
    assert explained, f"did not log why the API answer could not be used: {caplog.messages}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"there are log records at WARNING or above: {loud}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize("status", [301, 302, 307])
def test_generator_does_not_follow_api_redirect(
    status: int, fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A redirect from the API is not followed. It counts as a failed fetch, and the schedule estimate is used.

    No request goes to the redirect target.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [CannedResponse(b"", status=status, location=f"{fake_api.base_url}/moved")]
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    targets = [request.target for request in fake_api.requests]
    assert not [target for target in targets if target.startswith("/moved")], f"followed the redirect: {targets}"
    assert len(targets) == 1, f"did not fetch from the API exactly once: {targets}"
    assert user_agent == MAC_USER_AGENT_157, (
        f"result is not the schedule estimate 157, so the redirect was not treated as a failure: {user_agent}"
    )
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"there are log records at WARNING or above: {loud}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize("status", [404, 500, 301])
def test_r037_generator_closes_api_error_response(
    status: int, fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-037: When the API answers with an HTTP error or a redirect, the error response is closed and the estimate is used.

    Since Python 3.14, an error response left open raises a ResourceWarning at garbage collection. The test captures the
    error the fetch raised and checks that it is closed.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [CannedResponse(b"{}", status=status, location=f"{fake_api.base_url}/moved")]
    raised = record_http_errors(monkeypatch)

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert user_agent == MAC_USER_AGENT_157, (
        f"result for an HTTP {status} response is not the 2026-11-20 schedule estimate 157: {user_agent}"
    )
    assert [error.code for error in raised] == [status], f"the fetch did not raise an HTTP {status} error exactly once: {raised}"
    assert raised[0].closed, f"the HTTP {status} error response was not closed"


@pytest.mark.usefixtures("online")
def test_generator_logs_api_success_at_debug(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """When the major comes from the API rollout fractions, it is logged at DEBUG. No log says the estimate is used."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert user_agent == MAC_USER_AGENT_158, f"did not use the API's dominant major 158: {user_agent}"
    succeeded = [message for message in caplog.messages if "158" in message]
    assert succeeded, f"did not log the major 158 decided from the API: {caplog.messages}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"there are log records at WARNING or above: {loud}"
    estimated = [message for message in caplog.messages if "estimate" in message]
    assert not estimated, f"used the API value but logged that it uses the estimate: {estimated}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    "releases",
    [
        pytest.param([], id="no-releases"),
        pytest.param(
            [{"version": "158.0.1.1", "fraction": 0, "fractionGroup": "1", "pinnable": False}],
            id="zero-total",
        ),
        pytest.param(
            [{"version": "158.0.1.1", "fraction": 1, "fractionGroup": "1", "pinnable": True}],
            id="only-pinnable",
        ),
    ],
)
def test_generator_logs_estimate_use_when_api_cannot_decide(
    releases: list[dict[str, Any]],
    fake_api: FakeVersionHistoryApi,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When the API answers but the dominant major cannot be decided from it, the schedule estimate is used.

    A DEBUG log says so.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [CannedResponse(json.dumps({"releases": releases, "nextPageToken": ""}).encode())]
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert fake_api.requests, "did not fetch from the API"
    assert user_agent == MAC_USER_AGENT_157, (
        f"result is not the 2026-11-20 schedule estimate 157 when the dominant major cannot be decided: {user_agent}"
    )
    estimated = [message for message in caplog.messages if "estimate" in message]
    assert estimated, f"did not log why the estimate is used: {caplog.messages}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"there are log records at WARNING or above: {loud}"


@pytest.mark.usefixtures("online")
def test_r014_api_request_user_agent_has_package_version(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-014: The User-Agent of the API request names the package, the installed version, and the repository URL.

    This tells who sent the request. The version must equal the one in `pyproject.toml`, with no version text hard-coded.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    version = pyproject_value(load_pyproject(), "project", "version")

    _generator.HeaderGenerator().user_agent("mac")

    sent = [request.headers.get("user-agent") for request in fake_api.requests]
    assert sent == [f"macwinua/{version} (+https://github.com/Nuung/MacWinUA)"], f"User-Agent of the API request differs: {sent}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    ("today", "live", "estimate", "expected"),
    [
        # The pinned schedule was fetched on 2026-11-29, and the estimate for that day is 158.
        pytest.param(datetime.date(2026, 11, 29), 160, 158, 158, id="two-ahead-is-distrusted"),
        pytest.param(datetime.date(2026, 11, 29), 156, 158, 158, id="two-behind-is-distrusted"),
        pytest.param(datetime.date(2026, 11, 29), 159, 158, 159, id="one-ahead-is-trusted"),
        pytest.param(datetime.date(2026, 11, 29), 157, 158, 157, id="one-behind-is-trusted"),
        # Day 180 after the fetch date is 2027-05-28. 169 becomes stable on 05-11 and 170 on 05-25, so after the six-day lag
        # the estimate is 169.
        pytest.param(datetime.date(2027, 5, 28), 171, 169, 169, id="day-180-is-distrusted"),
        pytest.param(datetime.date(2027, 5, 29), 171, 169, 171, id="day-181-is-trusted"),
        # A date before the fetch date means the computer clock is wrong. The API reports the current state whatever the
        # clock says, so its value is used.
        pytest.param(datetime.date(2026, 11, 28), 160, 158, 160, id="before-generated-is-trusted"),
    ],
)
def test_generator_distrusts_live_major_far_from_schedule(
    today: datetime.date,
    live: int,
    estimate: int,
    expected: int,
    fake_api: FakeVersionHistoryApi,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Within 180 days of the built-in schedule's fetch date, an API major 2 or more away from the estimate is not trusted.

    During that period the schedule matches real releases, so the estimate is off by at most 1, and a value far from it
    means something is wrong on the API side. After the period the schedule may be stale, so the API value is used as is.
    The reason for distrust goes to a DEBUG log.
    """
    pin_schedule_and_date(monkeypatch, today)
    fake_api.responses = [CannedResponse(serving_body(live))]
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert fake_api.requests, "did not fetch from the API"
    wanted = MAC_USER_AGENT_158.replace("Chrome/158.0.0.0", f"Chrome/{expected}.0.0.0")
    assert user_agent == wanted, (
        f"on {today} with API {live} and estimate {estimate}, the major used differs from the expected {expected}: {user_agent}"
    )
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"there are log records at WARNING or above: {loud}"
    explained = [
        message
        for message in (record.getMessage() for record in caplog.records)
        if str(live) in message and str(estimate) in message
    ]
    if expected == live:
        assert not explained, f"trusted the API value but logged that it did not: {explained}"
    else:
        assert explained, f"did not log why the API value was not trusted (majors {live} and {estimate}): {caplog.messages}"


@pytest.mark.usefixtures("online")
def test_r015_generator_reuses_cache_across_instances(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-015: The constructor takes the cache directory. A later instance using the same directory does not ask the API again.

    The directory can be a string or a path object, and when it does not exist yet it is created along with its parents.
    The estimate for the date is 157, so the second instance's 158 comes from the cache.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    cache_dir = tmp_path / "new" / "cache"

    first = _generator.HeaderGenerator(cache_dir=str(cache_dir)).user_agent("mac")
    written = {path.name: json.loads(path.read_text(encoding="utf-8")) for path in tmp_path.rglob("*") if path.is_file()}
    second = _generator.HeaderGenerator(cache_dir=cache_dir).user_agent("mac")

    assert first == MAC_USER_AGENT_158, f"first instance did not use the API's dominant major 158: {first}"
    assert written == {CACHE_FILE_NAME: {"schema": 1, "major": 158, "fetched_at": "2026-11-20T12:00:00+00:00"}}, (
        f"did not write one cache file with the major and the fetch time to the given directory: {written}"
    )
    assert second == MAC_USER_AGENT_158, f"second instance did not use 158 from the cache: {second}"
    assert len(fake_api.requests) == 1, (
        f"second instance asked the API again despite the cache: {len(fake_api.requests)} requests"
    )


@pytest.mark.usefixtures("online")
def test_r015_generator_default_cache_dir_per_platform(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-015: Without a cache directory, the user cache directory that follows the operating system's convention is used.

    Only the running operating system is checked. The environment variables for the home and cache locations point to a
    temporary directory, and the test checks that the cache file appears at the conventional place under it and that the
    next instance uses that cache.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    conventional = {
        "darwin": home / "Library" / "Caches" / "macwinua",
        "win32": home / "AppData" / "Local" / "macwinua" / "Cache",
    }.get(sys.platform, home / ".cache" / "macwinua")

    first = _generator.HeaderGenerator().user_agent("mac")
    written = sorted(path for path in home.rglob("*") if path.is_file())
    second = _generator.HeaderGenerator().user_agent("mac")

    assert first == MAC_USER_AGENT_158, f"first instance did not use the API's dominant major 158: {first}"
    assert written == [conventional / CACHE_FILE_NAME], (
        f"did not write one cache file at the conventional place for {sys.platform}: {written}"
    )
    assert second == MAC_USER_AGENT_158, f"second instance did not use 158 from the cache: {second}"
    assert len(fake_api.requests) == 1, (
        f"second instance asked the API again despite the cache at the default place: {len(fake_api.requests)} requests"
    )


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b'{"schema": 1, "major": 15', id="cut-json"),
        pytest.param(b"\xff\xfe\x00", id="not-utf8"),
        pytest.param(b"[]", id="json-list"),
        pytest.param(b"[" * 100_000, id="deeply-nested"),
        pytest.param(cache_body(156, "2026-11-20T11:00:00+00:00", schema=2), id="other-schema"),
        pytest.param(b'{"schema": 1, "fetched_at": "2026-11-20T11:00:00+00:00"}', id="missing-major"),
        # R-026: The major field holds a value that is not an integer.
        pytest.param(cache_body("156", "2026-11-20T11:00:00+00:00"), id="major-is-a-string"),
        pytest.param(cache_body(True, "2026-11-20T11:00:00+00:00"), id="major-is-a-bool"),
        # R-024: The fetch time field holds a value that cannot be read as a time.
        pytest.param(cache_body(156, 1795176000), id="fetched-at-is-a-number"),
        pytest.param(cache_body(156, "yesterday"), id="fetched-at-is-not-a-time"),
        pytest.param(cache_body(156, "2026-11-20T11:00:00"), id="fetched-at-without-timezone"),
        # R-025: The fetch time is 1 second after the pinned "now".
        pytest.param(cache_body(156, "2026-11-20T12:00:01+00:00"), id="fetched-at-in-future"),
        # The major accepts only 1 through 9999.
        pytest.param(cache_body(0, "2026-11-20T11:00:00+00:00"), id="major-zero"),
        pytest.param(cache_body(10000, "2026-11-20T11:00:00+00:00"), id="major-over-9999"),
    ],
)
def test_r024_r025_r026_generator_ignores_bad_cache_file(
    content: bytes, fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-024, R-025, R-026: A cache file that is broken, has a wrong shape or type, or has a future time is ignored.

    No exception is raised, and the API is asked. Each case changes one thing in a valid cache (major 156, fetched an hour
    ago). The cache is then rewritten correctly with the fetched value.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    cache_file = tmp_path / CACHE_FILE_NAME
    cache_file.write_bytes(content)

    user_agent = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")

    assert len(fake_api.requests) == 1, (
        f"cache is unusable, but the API was not asked exactly once: {len(fake_api.requests)} requests"
    )
    assert user_agent == MAC_USER_AGENT_158, f"result is not the API's dominant major 158: {user_agent}"
    rewritten = json.loads(cache_file.read_text(encoding="utf-8"))
    assert rewritten == {"schema": 1, "major": 158, "fetched_at": "2026-11-20T12:00:00+00:00"}, (
        f"did not rewrite the unusable cache with the fetched value: {rewritten}"
    )


# Cache content with major 156 fetched an hour ago, which would be used if read as is.
USABLE_CACHE = cache_body(156, "2026-11-20T11:00:00+00:00")


def plant_fifo(path: pathlib.Path, elsewhere: pathlib.Path) -> list[int]:
    """Put a FIFO with no writer at the cache file path. A plain open blocks until a writer appears."""
    os.mkfifo(path)
    return []


def plant_fifo_with_content(path: pathlib.Path, elsewhere: pathlib.Path) -> list[int]:
    """Put a FIFO holding usable cache content at the cache file path. Return the file descriptors to close."""
    os.mkfifo(path)
    reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    writer = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
    os.write(writer, USABLE_CACHE)
    return [writer, reader]


def plant_large_file(path: pathlib.Path, elsewhere: pathlib.Path) -> list[int]:
    """Put a file with usable content, padded with spaces to one byte over 4 KiB, at the cache file path."""
    path.write_bytes(USABLE_CACHE + b" " * (4097 - len(USABLE_CACHE)))
    return []


def plant_symlink(path: pathlib.Path, elsewhere: pathlib.Path) -> list[int]:
    """Put a symlink at the cache file path that points to a usable cache file elsewhere."""
    elsewhere.write_bytes(USABLE_CACHE)
    path.symlink_to(elsewhere)
    return []


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    "plant",
    [
        pytest.param(
            plant_fifo, id="fifo", marks=pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="the operating system has no FIFO")
        ),
        pytest.param(
            plant_fifo_with_content,
            id="fifo-with-content",
            marks=pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="the operating system has no FIFO"),
        ),
        pytest.param(plant_large_file, id="over-4-kib"),
        pytest.param(
            plant_symlink,
            id="symlink",
            marks=pytest.mark.skipif(
                not hasattr(os, "O_NOFOLLOW"), reason="the operating system has no flag to open without following symlinks"
            ),
        ),
    ],
)
def test_generator_ignores_cache_path_that_is_not_a_small_regular_file(
    plant: Callable[[pathlib.Path, pathlib.Path], list[int]],
    fake_api: FakeVersionHistoryApi,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """A non-regular file or a file over 4 KiB at the cache file path is ignored without blocking or following it.

    The API is then asked. The test places a FIFO, a large file, or a symlink to another place. Each must be ignored even
    when it holds content that would be usable once read (major 156).
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    descriptors = plant(cache_dir / CACHE_FILE_NAME, tmp_path / "elsewhere.json")
    try:
        user_agent = _generator.HeaderGenerator(cache_dir=cache_dir).user_agent("mac")
    finally:
        for descriptor in descriptors:
            os.close(descriptor)

    assert len(fake_api.requests) == 1, (
        f"cache path is unusable, but the API was not asked exactly once: {len(fake_api.requests)} requests"
    )
    assert user_agent == MAC_USER_AGENT_158, f"result is not the API's dominant major 158: {user_agent}"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not express directory permissions this way")
@pytest.mark.usefixtures("online")
def test_generator_creates_cache_dir_only_for_the_user(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A cache directory created because it is missing can be read, written, and entered by the user only (0700).

    Other users cannot place or change a cache file in it. The umask is set to 022 to check that the mode does not depend
    on the umask.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    cache_dir = tmp_path / "new" / "cache"
    previous_umask = os.umask(0o022)
    try:
        _generator.HeaderGenerator(cache_dir=cache_dir).user_agent("mac")
    finally:
        os.umask(previous_umask)

    assert len(fake_api.requests) == 1, f"did not fetch from the API exactly once: {len(fake_api.requests)} requests"
    mode = stat.S_IMODE(cache_dir.stat().st_mode)
    assert mode == 0o700, f"mode of the new cache directory is not 0700: {oct(mode)}"


@pytest.mark.usefixtures("online")
def test_r010_generator_keeps_previous_cache_file_when_replace_fails(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-010: The cache is written in full under another name and then renamed into place. A failed rename keeps the old file.

    The TTL is 0, so the API is asked and the cache rewritten even though a cache exists. A failed write raises no
    exception, and the fetched major is still used.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    cache_file = tmp_path / CACHE_FILE_NAME
    previous = cache_body(157, "2026-11-20T11:00:00+00:00")
    cache_file.write_bytes(previous)

    def refuse_to_replace(source: Any, destination: Any) -> None:
        raise OSError(f"rename disabled by the test: {source} -> {destination}")

    monkeypatch.setattr(os, "replace", refuse_to_replace)

    user_agent = _generator.HeaderGenerator(cache_dir=tmp_path, cache_ttl=datetime.timedelta(0)).user_agent("mac")

    assert len(fake_api.requests) == 1, f"TTL is 0, but the API was not asked exactly once: {len(fake_api.requests)} requests"
    assert user_agent == MAC_USER_AGENT_158, f"did not use 158 from the API when the cache write failed: {user_agent}"
    assert cache_file.read_bytes() == previous, f"the rename failed, but the old cache file changed: {cache_file.read_bytes()!r}"
    left = sorted(path.name for path in tmp_path.iterdir())
    assert left == [CACHE_FILE_NAME], f"a partly written temporary file is left in the cache directory: {left}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    "name",
    [
        pytest.param("bad\0dir", id="nul"),
        pytest.param("bad\ud800dir", id="lone-surrogate"),
    ],
)
def test_r061_generator_keeps_api_major_when_cache_path_is_unusable(
    name: str, fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-061: When a NUL or a lone surrogate in the cache directory path makes the cache unusable, the API major is still used.

    No backoff starts either. The TTL is 0, so with a backoff the second call would skip the API and return the schedule
    estimate 157.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    generator = _generator.HeaderGenerator(cache_dir=tmp_path / name, cache_ttl=datetime.timedelta(0))

    user_agents = [generator.user_agent("mac") for _ in range(2)]

    assert user_agents == [MAC_USER_AGENT_158] * 2, (
        f"dropped the API's dominant major 158 when the cache path is unusable: {user_agents}"
    )
    assert len(fake_api.requests) == 2, (
        "a fetch that could not write the cache started a backoff, so the API was not asked again: "
        f"{len(fake_api.requests)} requests"
    )


@pytest.mark.usefixtures("online")
def test_generator_refetches_after_cache_ttl_expires(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A fetched major is reused for 24 hours without asking again.

    After 24 hours, both the memo and the file cache are dropped and the API is asked again.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    clock = [CACHE_NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    generator = _generator.HeaderGenerator(cache_dir=tmp_path)
    counts: list[int] = []

    generator.user_agent("mac")
    counts.append(len(fake_api.requests))
    clock[0] = CACHE_NOW + datetime.timedelta(hours=23, minutes=59)
    generator.user_agent("mac")
    _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")
    counts.append(len(fake_api.requests))
    clock[0] = CACHE_NOW + datetime.timedelta(hours=24, minutes=1)
    generator.user_agent("mac")
    counts.append(len(fake_api.requests))
    # The file cache was just fetched and written again, so it is fresh and a new instance does not ask.
    _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")
    counts.append(len(fake_api.requests))

    assert counts == [1, 1, 2, 2], (
        f"request counts are not 1 at first, still 1 within 24 hours, 2 after 24 hours, and still 2 for a new instance: {counts}"
    )


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda generator: generator.get_headers("mac", "139"), id="headers-version-is-a-string"),
        pytest.param(lambda generator: generator.user_agent("mac", "139"), id="user-agent-version-is-a-string"),
        pytest.param(lambda generator: generator.get_headers("mac", extra_headers={"X Y": "1"}), id="bad-extra-headers"),
        pytest.param(lambda generator: generator.get_headers("linux"), id="unknown-platform"),
    ],
)
def test_generator_validates_arguments_before_online_fetch(
    call: Callable[[_generator.HeaderGenerator], object], fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bad arguments that can be detected without the current major are rejected before the API is asked.

    The error comes at once even when the API is slow. The fake API's gate is closed and the deadline is 0. If the check
    came after the fetch, a fetch thread would start and make one request. After opening the gate, the test waits for the
    fetch threads to end and counts the requests.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    fake_api.gate.clear()
    generator = _generator.HeaderGenerator()

    with pytest.raises(_chrome.UAError) as caught:
        call(generator)
    fake_api.gate.set()
    unfinished = join_fetch_threads()

    assert_value_error(caught.value)
    assert not unfinished, f"the gate is open, but the fetch thread did not end: {unfinished}"
    assert not fake_api.requests, f"the arguments are bad, but the API was asked first: {len(fake_api.requests)} requests"


def test_generator_rejects_negative_cache_ttl() -> None:
    """The cache TTL must be zero or greater. A negative one is rejected at creation with the reason, offline too."""
    for offline in (False, True):
        with pytest.raises(_chrome.UAError) as caught:
            _generator.HeaderGenerator(offline=offline, cache_ttl=datetime.timedelta(seconds=-1))

        assert_value_error(caught.value)
        assert "cache_ttl" in str(caught.value), f"error does not name the bad argument: {caught.value}"


@pytest.mark.parametrize(
    ("arguments", "received"),
    [
        pytest.param({"cache_ttl": 3600}, "3600 (int)", id="ttl-int"),
        pytest.param({"cache_ttl": "24h"}, "'24h' (str)", id="ttl-str"),
        pytest.param({"cache_dir": 1}, "1 (int)", id="dir-int"),
        pytest.param({"cache_dir": b"cache"}, "b'cache' (bytes)", id="dir-bytes"),
    ],
)
def test_generator_rejects_cache_arguments_of_wrong_type(arguments: dict[str, Any], received: str) -> None:
    """The cache TTL accepts only a `timedelta`, and the cache directory only a string or a path.

    Other types are rejected at creation with the reason.
    """
    (name,) = arguments
    for offline in (False, True):
        with pytest.raises(_chrome.UAError) as caught:
            _generator.HeaderGenerator(offline=offline, **arguments)

        assert_value_error(caught.value)
        assert name in str(caught.value), f"error does not name the bad argument: {caught.value}"
        assert received in str(caught.value), f"error does not show the value given and its type: {caught.value}"


def test_generator_rejects_empty_cache_dir() -> None:
    """An empty string as the cache directory is rejected at creation.

    Accepted as is, it would become the current directory and put the cache file in the working directory. A relative path
    is accepted as given, relative to the current directory. The same check runs offline.
    """
    for offline in (False, True):
        with pytest.raises(_chrome.UAError) as caught:
            _generator.HeaderGenerator(offline=offline, cache_dir="")

        assert_value_error(caught.value)
        assert "cache_dir" in str(caught.value), f"error does not name the bad argument: {caught.value}"


@pytest.mark.usefixtures("online")
def test_r012_generator_first_call_does_not_wait_for_slow_api(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R-012: When the API answers late, the call waits only until the deadline and returns the schedule estimate.

    The fetch goes on in the background. The fake API does not answer because its gate is closed. The deadline is 0, so the
    test does not depend on timing. If the fetch thread is still alive when the estimate comes back, the call did not wait
    for the fetch to finish.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    fake_api.gate.clear()
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")
    still_fetching = [thread for thread in threading.enumerate() if thread.name == FETCH_THREAD_NAME and thread.is_alive()]

    assert user_agent == MAC_USER_AGENT_157, (
        f"result is not the 2026-11-20 schedule estimate 157 when the API does not answer: {user_agent}"
    )
    assert still_fetching, "no fetch thread is running in the background when the call returns"
    explained = [message for message in caplog.messages if "deadline" in message]
    assert explained, f"did not log that the fetch missed the deadline and the estimate is used: {caplog.messages}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"there are log records at WARNING or above: {loud}"


@pytest.mark.usefixtures("online")
def test_generator_does_not_keep_process_alive_for_hung_api(tmp_path: pathlib.Path) -> None:
    """R-077: When the API takes the request and never answers, a process that made an online call still exits.

    It does not wait for the background fetch. A fetch that never ends shows up only at process exit, so the test runs in a
    new process. Going past the bound counts as a failure.
    """
    result = run_probe(
        HUNG_API_PROBE, str(tmp_path), stuck="process that asked an API that never answers; the fetch thread blocks exit"
    )

    assert result.returncode == 0, f"probe failed (exit code {result.returncode}):\n{result.stdout}{result.stderr}"
    printed = result.stdout.splitlines()
    assert len(printed) == 2 and printed[0].startswith("Mozilla/5.0 (Macintosh;"), f"the call did not return a mac UA: {printed}"
    assert printed[1] == "GET", f"the fetch sent no request to the silent API, so no hanging fetch was set up: {printed}"


@pytest.mark.usefixtures("online")
def test_r109_generator_survives_deeply_nested_api_response_on_small_thread_stack(tmp_path: pathlib.Path) -> None:
    """R-109: A response nested far too deep falls back to the schedule estimate, even with 1 MiB thread stacks.

    On Python 3.12 and 3.13 the JSON parser recursed once per level in C on the fetch thread, overflowed the stack, and killed
    the whole process. A crash shows up only as the exit of a process, so the test runs in a new one.
    """
    result = run_probe(NESTED_API_PROBE, str(tmp_path), stuck="process that read a deeply nested API response")

    assert result.returncode == 0, f"probe failed (exit code {result.returncode}):\n{result.stdout}{result.stderr}"
    printed = result.stdout.splitlines()
    assert len(printed) == 1 and printed[0].startswith("Mozilla/5.0 (Macintosh;"), f"the call did not return a mac UA: {printed}"


@pytest.mark.usefixtures("online")
def test_generator_concurrent_calls_share_one_fetch(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """When several threads call one generator together, the API fetch runs once.

    The other calls wait for that fetch to finish and use the same value. Eight threads start at once, and the gate opens
    after one fetch reaches the fake API and is held at the gate.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    real_fetch = _adapters.fetch_serving_releases
    fetches: list[int] = []

    def counting_fetch() -> list[_chrome.ServingRelease]:
        fetches.append(1)
        return real_fetch()

    monkeypatch.setattr(_adapters, "fetch_serving_releases", counting_fetch)
    fake_api.gate.clear()
    generator = _generator.HeaderGenerator()
    barrier = threading.Barrier(8)
    user_agents: list[str] = []

    def call() -> None:
        barrier.wait(JOIN_TIMEOUT_SECONDS)
        user_agents.append(generator.user_agent("mac"))

    callers = [threading.Thread(target=call, daemon=True) for _ in range(8)]
    for caller in callers:
        caller.start()
    reached_api = fake_api.wait_for_requests(1)
    fake_api.gate.set()
    for caller in callers:
        caller.join(JOIN_TIMEOUT_SECONDS)

    assert reached_api, "no call's fetch reached the fake API"
    assert not any(caller.is_alive() for caller in callers), "the gate is open, but some calls did not return"
    assert len(fetches) == 1, f"the eight concurrent calls did not share one fetch: {len(fetches)} fetches"
    assert user_agents == [MAC_USER_AGENT_158] * 8, f"not every call got the API's dominant major 158: {user_agents}"


@pytest.mark.usefixtures("online")
def test_r011_r027_instances_do_not_block_each_other(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-011, R-027: While one instance's call waits for the API, another instance's call is not blocked and gets an answer.

    The fake API holds only the first request at its gate and answers the next one at once. The deadline is long, so the
    first instance's call stays held at the gate.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [CannedResponse(SERVING_BODY), CannedResponse(SERVING_BODY, ignores_gate=True)]
    fake_api.gate.clear()
    waiting, free = _generator.HeaderGenerator(), _generator.HeaderGenerator()
    user_agents: dict[str, str] = {}
    waiting_call = threading.Thread(target=lambda: user_agents.update(waiting=waiting.user_agent("mac")), daemon=True)
    free_call = threading.Thread(target=lambda: user_agents.update(free=free.user_agent("mac")), daemon=True)

    waiting_call.start()
    first_request_arrived = fake_api.wait_for_requests(1)
    free_call.start()
    free_call.join(JOIN_TIMEOUT_SECONDS)
    answered_while_other_waits = dict(user_agents)
    other_still_waiting = waiting_call.is_alive()
    fake_api.gate.set()
    waiting_call.join(JOIN_TIMEOUT_SECONDS)

    assert first_request_arrived, "the first instance's request did not reach the fake API"
    assert answered_while_other_waits == {"free": MAC_USER_AGENT_158}, (
        f"the second instance did not get the API value 158 while the other instance waited: {answered_while_other_waits}"
    )
    assert other_still_waiting, (
        "the first instance's call had already ended when the second got its answer, so no blocking was seen"
    )
    assert user_agents.get("waiting") == MAC_USER_AGENT_158, (
        f"the first instance did not get 158 after the gate opened: {user_agents}"
    )


@pytest.mark.usefixtures("online")
def test_generator_uses_late_fetch_result_without_new_request(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When a fetch finishes after its deadline, the next call uses that late value without asking the API again.

    The first call has already returned the estimate by then.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    fake_api.gate.clear()
    generator = _generator.HeaderGenerator()

    before_answer = generator.user_agent("mac")
    fake_api.gate.set()
    unfinished = join_fetch_threads()
    after_answer = generator.user_agent("mac")

    assert before_answer == MAC_USER_AGENT_157, (
        f"the call before the API answered did not return the estimate 157: {before_answer}"
    )
    assert not unfinished, f"the gate is open, but the fetch thread did not end: {unfinished}"
    assert after_answer == MAC_USER_AGENT_158, f"the next call did not use the late API value 158: {after_answer}"
    assert len(fake_api.requests) == 1, f"asked the API again despite the late value: {len(fake_api.requests)} requests"


@pytest.mark.usefixtures("online")
def test_generator_does_not_wait_again_while_overdue_fetch_is_running(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A call made while an overdue fetch is still running returns the schedule estimate at once, without waiting again.

    The first call starts the fetch with deadline 0 and returns. The deadline is then made long, so a next call that waits
    for the fetch is held at the gate. After the gate opens, the late value is used as is.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    fake_api.gate.clear()
    generator = _generator.HeaderGenerator()
    first = generator.user_agent("mac")
    fetch_in_progress = fake_api.wait_for_requests(1)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    user_agents: list[str] = []
    second_call = threading.Thread(target=lambda: user_agents.append(generator.user_agent("mac")), daemon=True)

    second_call.start()
    second_call.join(JOIN_TIMEOUT_SECONDS)
    answered_while_fetching = list(user_agents)
    fake_api.gate.set()
    second_call.join(JOIN_TIMEOUT_SECONDS)
    unfinished = join_fetch_threads()
    after_answer = generator.user_agent("mac")

    assert first == MAC_USER_AGENT_157, f"the fetch held at the gate answered within deadline 0: {first}"
    assert fetch_in_progress, "the first call's fetch did not reach the fake API, so no fetch was in flight"
    assert answered_while_fetching == [MAC_USER_AGENT_157], (
        f"while the overdue fetch ran, the next call waited again instead of returning 157: {answered_while_fetching}"
    )
    assert not unfinished, f"the gate is open, but the fetch thread did not end: {unfinished}"
    assert after_answer == MAC_USER_AGENT_158, f"the later call did not use the late API value 158: {after_answer}"
    assert len(fake_api.requests) == 1, f"requests other than the one fetch went to the API: {len(fake_api.requests)} requests"


@pytest.mark.usefixtures("online")
def test_generator_suppresses_retry_for_ten_minutes(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """After a failed fetch, the API is not asked again for 10 minutes and the schedule estimate is used.

    After 10 minutes it is asked again. This backoff after a failure wins even when a TTL of 0 would ask on every call.
    Without a network, calls then do not wait each time.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    clock = [CACHE_NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    fake_api.responses = [CannedResponse(b'{"error": {"code": 500, "status": "INTERNAL"}}', status=500)]
    generator = _generator.HeaderGenerator(cache_ttl=datetime.timedelta(0))
    user_agents: list[str] = []
    counts: list[int] = []

    for elapsed in (datetime.timedelta(0), datetime.timedelta(minutes=9, seconds=59), datetime.timedelta(minutes=10)):
        clock[0] = CACHE_NOW + elapsed
        user_agents.append(generator.user_agent("mac"))
        unfinished = join_fetch_threads()
        assert not unfinished, f"the fetch thread did not end: {unfinished}"
        counts.append(len(fake_api.requests))

    assert user_agents == [MAC_USER_AGENT_157] * 3, f"did not return the schedule estimate 157 while the API fails: {user_agents}"
    assert counts == [1, 1, 2], f"request counts are not 1 at the failure, still 1 after 9 min 59 s, and 2 after 10 min: {counts}"


@pytest.mark.usefixtures("online")
def test_generator_new_instances_do_not_fetch_again_while_overdue_fetch_is_running(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-079: While an overdue fetch runs, a new instance using the same cache file neither waits nor starts another fetch.

    Faced with a name lookup that never ends, a program that creates and drops instances quickly must not wait until the
    deadline on every call or pile up threads. The first instance starts the fetch with deadline 0 and returns. The deadline
    is then made long, so any call that waits for the fetch is held at the gate. Calling the first instance again also
    returns at once. When the gate opens and that fetch succeeds, the backoff is lifted and the next new instance uses the
    API value.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.gate.clear()
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    first = _generator.HeaderGenerator(cache_dir=tmp_path)
    first_answer = first.user_agent("mac")
    fetch_waiting = fake_api.wait_for_requests(1)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    later: list[str] = []

    def call_while_fetching() -> None:
        later.extend(_generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac") for _ in range(3))
        later.append(first.user_agent("mac"))

    calls = threading.Thread(target=call_while_fetching, daemon=True)
    calls.start()
    calls.join(JOIN_TIMEOUT_SECONDS)
    answered_while_fetching = list(later)
    fetch_threads = [thread for thread in threading.enumerate() if thread.name == FETCH_THREAD_NAME]
    fake_api.gate.set()
    calls.join(JOIN_TIMEOUT_SECONDS)
    unfinished = join_fetch_threads()
    after_success = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")

    assert first_answer == MAC_USER_AGENT_157, f"the fetch held at the gate answered within deadline 0: {first_answer}"
    assert fetch_waiting, "the first instance's fetch did not reach the fake API, so no overdue fetch was set up"
    assert answered_while_fetching == [MAC_USER_AGENT_157] * 4, (
        "while the overdue fetch ran, the three new instances and the first instance waited instead of returning the "
        f"estimate 157 at once: {answered_while_fetching}"
    )
    assert len(fetch_threads) == 1, f"there is not exactly one fetch thread while the overdue fetch runs: {len(fetch_threads)}"
    assert not unfinished, f"the gate is open, but the fetch thread did not end: {unfinished}"
    assert after_success == MAC_USER_AGENT_158, (
        f"the backoff stayed after the late successful fetch, so the new instance did not use the API's 158: {after_success}"
    )
    assert len(fake_api.requests) == 1, f"requests other than the one fetch went to the API: {len(fake_api.requests)} requests"


@pytest.mark.usefixtures("online")
def test_r110_generator_new_instances_do_not_fetch_again_after_backoff_while_overdue_fetch_runs(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-110: After the 10-minute backoff ends, new instances on the same cache file still do not fetch while the old fetch runs.

    A peer that sends a byte every second never trips the 2-second socket timeout, so a fetch can run for weeks. Each window
    after the backoff used to add one stuck thread per new instance. The first instance starts the fetch with deadline 0 and
    returns. The clock then moves 11 minutes on and the deadline is made long, so any call that waits for the fetch is held at
    the gate.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    clock = [CACHE_NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    fake_api.gate.clear()
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    first_answer = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")
    fetch_waiting = fake_api.wait_for_requests(1)
    clock[0] = CACHE_NOW + datetime.timedelta(minutes=11)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    later: list[str] = []

    def call_after_backoff() -> None:
        later.extend(_generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac") for _ in range(3))

    calls = threading.Thread(target=call_after_backoff, daemon=True)
    calls.start()
    calls.join(JOIN_TIMEOUT_SECONDS)
    answered_while_fetching = list(later)
    fetch_threads = [thread for thread in threading.enumerate() if thread.name == FETCH_THREAD_NAME]
    fake_api.gate.set()
    calls.join(JOIN_TIMEOUT_SECONDS)

    assert first_answer == MAC_USER_AGENT_157, f"the fetch held at the gate answered within deadline 0: {first_answer}"
    assert fetch_waiting, "the first instance's fetch did not reach the fake API, so no overdue fetch was set up"
    assert answered_while_fetching == [MAC_USER_AGENT_157] * 3, (
        f"after the backoff, the new instances waited instead of returning the estimate 157 at once: {answered_while_fetching}"
    )
    assert len(fetch_threads) == 1, f"there is not exactly one fetch thread while the overdue fetch runs: {len(fetch_threads)}"
    assert len(fake_api.requests) == 1, f"requests other than the one fetch went to the API: {len(fake_api.requests)} requests"


@pytest.mark.usefixtures("online")
def test_r115_generator_fetches_despite_overdue_record_whose_thread_ended(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-115: A record of an overdue fetch whose thread no longer runs does not stop new fetches on that cache file.

    A child forked inside a signal handler, between the check that the fetch is still in flight and the line that records
    it, keeps such a record. The child has no fetch thread to remove it, so no instance on that cache file would fetch there
    again. The test plants the record directly.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    ended = threading.Thread(target=lambda: None)
    ended.start()
    ended.join()
    stale = _adapters._Fetch(tmp_path / CACHE_FILE_NAME, overdue=True, thread=ended)
    _adapters._OVERDUE_RUNNING[stale.cache_file] = {stale}

    user_agent = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")

    assert user_agent == MAC_USER_AGENT_158, f"a record left by an ended thread kept the instance on the estimate: {user_agent}"
    assert len(fake_api.requests) == 1, f"the instance did not fetch from the API: {len(fake_api.requests)} requests"


@pytest.mark.usefixtures("online")
def test_generator_success_right_after_deadline_leaves_no_suppression(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-082: When the fetch succeeds right after the deadline, a new instance using the same cache file still uses the API value.

    The backoff does not hold it. This is the case where the waiting call wakes on timeout and, before it takes the lock
    again, the fetch succeeds and lifts the backoff. A done event that really waits for the fetch to finish and then
    reports a timeout makes that order deterministic.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))

    class DoneAfterDeadline(threading.Event):
        """Return False after waiting for the fetch to finish, as if it had not finished before the deadline."""

        def wait(self, timeout: float | None = None) -> bool:
            super().wait(JOIN_TIMEOUT_SECONDS)
            return False

    real_fetch = _adapters._Fetch
    monkeypatch.setattr(_adapters, "_Fetch", lambda cache_file: real_fetch(cache_file, done=DoneAfterDeadline()))
    timed_out = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")
    monkeypatch.setattr(_adapters, "_Fetch", real_fetch)
    unfinished = join_fetch_threads()

    after_success = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")

    assert timed_out == MAC_USER_AGENT_157, f"the call that reported a timeout did not return the estimate 157: {timed_out}"
    assert not unfinished, f"the fetch thread did not end: {unfinished}"
    assert after_success == MAC_USER_AGENT_158, (
        "the backoff stayed after a fetch that succeeded right after the deadline, so the new instance did not use the "
        f"API's 158: {after_success}"
    )


@pytest.mark.usefixtures("online")
def test_generator_call_again_while_fetch_thread_starts_does_not_wait(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-083, R-085: A reentrant call in the same thread while the fetch thread starts returns the schedule estimate at once.

    It neither starts another fetch nor waits for that fetch. This is the case where a signal handler that runs while the
    thread is starting calls the same generator. The test replaces the start function to call again at that moment. The
    outer call holds the lock, so that fetch cannot finish, and a reentrant call that waited would run past the deadline
    for nothing and mark the fetch overdue. The deadline is the library's 2 seconds, and the test checks that the outer
    call waits for that fetch and gets the API value.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 2.0)
    generator = _generator.HeaderGenerator()
    real_start = threading.Thread.start
    calls_again = [generator]
    answers_again: list[str] = []

    def start_then_call_again(self: threading.Thread) -> None:
        real_start(self)
        if self.name == FETCH_THREAD_NAME and calls_again:
            answers_again.append(calls_again.pop().user_agent("mac"))

    monkeypatch.setattr(threading.Thread, "start", start_then_call_again)
    outer = generator.user_agent("mac")

    assert answers_again == [MAC_USER_AGENT_157], (
        f"the reentrant call during thread start did not return the estimate 157: {answers_again}"
    )
    assert outer == MAC_USER_AGENT_158, (
        "the reentrant call waited for a fetch that could not finish and marked it overdue, so the outer call did not get "
        f"the API's 158: {outer}"
    )
    assert len(fake_api.requests) == 1, f"requests other than the one fetch went to the API: {len(fake_api.requests)} requests"


@pytest.mark.usefixtures("online")
def test_generator_call_again_while_fetch_is_prepared_does_not_start_another(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-086: A reentrant call in the same thread before the fetch is marked in flight returns the estimate without a fetch.

    It starts no fetch of its own. This is the case where a signal handler that runs while the fetch record is being
    created calls the same generator. The test replaces the function that creates the fetch record to call again at that
    moment. The deadline is the library's 2 seconds, and the test checks that the outer call waits for its one fetch and
    gets the API value.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 2.0)
    generator = _generator.HeaderGenerator()
    real_fetch = _adapters._Fetch
    calls_again = [generator]
    answers_again: list[str] = []

    def call_again_then_prepare(cache_file: pathlib.Path | None) -> _adapters._Fetch:
        if calls_again:
            answers_again.append(calls_again.pop().user_agent("mac"))
        return real_fetch(cache_file)

    monkeypatch.setattr(_adapters, "_Fetch", call_again_then_prepare)
    outer = generator.user_agent("mac")
    unfinished = join_fetch_threads()

    assert answers_again == [MAC_USER_AGENT_157], (
        f"the reentrant call while the fetch record was created did not return the estimate 157: {answers_again}"
    )
    assert not unfinished, f"the fetch thread did not end: {unfinished}"
    assert len(fake_api.requests) == 1, f"the reentrant call started its own fetch: {len(fake_api.requests)} requests"
    assert outer == MAC_USER_AGENT_158, f"the outer call did not get the API's 158: {outer}"


@pytest.mark.usefixtures("online")
def test_generator_overdue_fetch_suppresses_even_with_expired_retry_entry(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-084: An overdue fetch sets a backoff even when an earlier failure's backoff entry has expired.

    New instances then start no more fetches. This is the case where a fetch started again 10 minutes after a failure is
    stuck on an API that does not answer. The clock is frozen, and a backoff entry whose retry time is exactly now is
    placed under the same cache key. The first instance starts the fetch with deadline 0 and returns. The deadline is then
    made long, so a new instance that started a fetch and waited would be held at the gate.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    _adapters._RETRY_AT[tmp_path / _adapters._CACHE_FILE_NAME] = CACHE_NOW
    fake_api.gate.clear()
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    first_answer = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")
    fetch_waiting = fake_api.wait_for_requests(1)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    later: list[str] = []
    calls = threading.Thread(
        target=lambda: later.append(_generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")), daemon=True
    )
    calls.start()
    calls.join(JOIN_TIMEOUT_SECONDS)
    answered_while_fetching = list(later)
    fake_api.gate.set()
    calls.join(JOIN_TIMEOUT_SECONDS)
    unfinished = join_fetch_threads()

    assert first_answer == MAC_USER_AGENT_157, f"the fetch held at the gate answered within deadline 0: {first_answer}"
    assert fetch_waiting, "the first instance's fetch did not reach the fake API, so no overdue fetch was set up"
    assert not unfinished, f"the gate is open, but the fetch thread did not end: {unfinished}"
    assert len(fake_api.requests) == 1, (
        "with an expired backoff entry, the overdue fetch set no backoff, so a new instance started another fetch: "
        f"{len(fake_api.requests)} requests"
    )
    assert answered_while_fetching == [MAC_USER_AGENT_157], (
        f"while the overdue fetch ran, the new instance waited instead of returning the estimate 157: {answered_while_fetching}"
    )


@pytest.mark.usefixtures("online")
def test_generator_retry_suppression_is_shared_by_instances_using_same_cache(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """After a failed fetch, other instances using the same cache file also skip the API for 10 minutes.

    An instance using another cache directory asks on its own. Instances running without a file cache share one backoff
    too. Without a network, a program that creates and drops instances quickly then does not ask again for each instance.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    clock = [CACHE_NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    fake_api.responses = [CannedResponse(b'{"error": {"code": 500, "status": "INTERNAL"}}', status=500)]
    counts: list[int] = []

    def call_new_instance(**arguments: Any) -> None:
        _generator.HeaderGenerator(**arguments).user_agent("mac")
        unfinished = join_fetch_threads()
        assert not unfinished, f"the fetch thread did not end: {unfinished}"
        counts.append(len(fake_api.requests))

    call_new_instance(cache_dir=tmp_path / "shared")
    call_new_instance(cache_dir=tmp_path / "shared")
    call_new_instance(cache_dir=tmp_path / "other")
    monkeypatch.setattr(_adapters, "default_cache_dir", lambda platform: None)
    call_new_instance()
    call_new_instance()
    clock[0] = CACHE_NOW + datetime.timedelta(minutes=10)
    call_new_instance(cache_dir=tmp_path / "shared")

    assert counts == [1, 1, 2, 3, 3, 4], (
        "request counts are not 1 at the failure, still 1 for a new instance on the same cache, 2 for another cache, "
        f"3 for an instance without a file cache, still 3 for one more such instance, and 4 after 10 minutes: {counts}"
    )


@pytest.mark.usefixtures("online")
def test_generator_success_clears_retry_suppression_of_same_cache(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A successful fetch by an instance using the same cache file clears the backoff set by another instance's failure.

    The first instance's fetch is held at the gate, and meanwhile the second instance's fetch fails and sets a backoff.
    After the gate opens and the first fetch succeeds, a third instance with TTL 0 asks again without waiting 10 minutes.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    failure = CannedResponse(b'{"error": {"code": 500, "status": "INTERNAL"}}', status=500, ignores_gate=True)
    fake_api.responses = [CannedResponse(SERVING_BODY), failure, CannedResponse(SERVING_BODY, ignores_gate=True)]
    fake_api.gate.clear()
    arguments: dict[str, Any] = {"cache_dir": tmp_path, "cache_ttl": datetime.timedelta(0)}
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    _generator.HeaderGenerator(**arguments).user_agent("mac")
    first_fetch_waiting = fake_api.wait_for_requests(1)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    # Clear the backoff and the overdue mark set by that fetch. The case under test is a call below that starts a new fetch
    # while the first one still runs, as a fetch started before the first one became overdue does.
    monkeypatch.setattr(_adapters, "_RETRY_AT", {})
    monkeypatch.setattr(_adapters, "_OVERDUE_RUNNING", {})
    while_failed = _generator.HeaderGenerator(**arguments).user_agent("mac")
    fake_api.gate.set()
    unfinished = join_fetch_threads()

    after_success = _generator.HeaderGenerator(**arguments).user_agent("mac")

    assert first_fetch_waiting, "the first instance's fetch did not reach the fake API, so the blocked state was not set up"
    assert while_failed == MAC_USER_AGENT_157, (
        f"the second instance's fetch failed, but the result is not the schedule estimate 157: {while_failed}"
    )
    assert not unfinished, f"the gate is open, but the fetch thread did not end: {unfinished}"
    assert after_success == MAC_USER_AGENT_158, (
        f"the backoff stayed after the successful fetch, so 158 was not obtained: {after_success}"
    )
    assert len(fake_api.requests) == 3, (
        f"the third instance did not ask the API after the successful fetch: {len(fake_api.requests)} requests"
    )


@pytest.mark.usefixtures("online")
def test_generator_zero_ttl_refetches_on_success(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """With a TTL of 0, every call asks the API again, even while fetches succeed.

    Neither the fresh memo nor the file cache just written is used. The clock is frozen, to check that a TTL of 0 counts as
    expired even at the very instant of the fetch.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    generator = _generator.HeaderGenerator(cache_dir=tmp_path, cache_ttl=datetime.timedelta(0))

    user_agents = [generator.user_agent("mac") for _ in range(3)]

    assert user_agents == [MAC_USER_AGENT_158] * 3, f"not every call returned the API's dominant major 158: {user_agents}"
    assert len(fake_api.requests) == 3, (
        f"TTL is 0, but three calls did not make three requests: {len(fake_api.requests)} requests"
    )


@pytest.mark.usefixtures("online")
def test_generator_recovers_after_interrupt_while_fetch_thread_starts(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-089: A `KeyboardInterrupt` while the fetch thread starts does not leave the unstarted fetch marked in flight.

    If it did, later calls on that instance would wait until the deadline for a fetch that never ends. The deadline stays
    long and the call runs in a test thread, so any waiting shows up in the bounded join.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    real_start = threading.Thread.start
    interrupted: list[bool] = []

    def interrupt_first_fetch_start(self: threading.Thread) -> None:
        if self.name == FETCH_THREAD_NAME and not interrupted:
            interrupted.append(True)
            raise KeyboardInterrupt
        real_start(self)

    monkeypatch.setattr(threading.Thread, "start", interrupt_first_fetch_start)
    generator = _generator.HeaderGenerator()
    with pytest.raises(KeyboardInterrupt):
        generator.user_agent("mac")
    user_agents: list[str] = []
    calls = threading.Thread(target=lambda: user_agents.append(generator.user_agent("mac")), daemon=True)

    calls.start()
    calls.join(JOIN_TIMEOUT_SECONDS)

    assert not calls.is_alive(), (
        f"the next call did not return within {JOIN_TIMEOUT_SECONDS} seconds, waiting for a fetch that never started"
    )
    assert user_agents == [MAC_USER_AGENT_158], f"the next call did not fetch again and return the API value 158: {user_agents}"


@pytest.mark.usefixtures("online")
def test_generator_falls_back_when_thread_cannot_start(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """When the fetch thread cannot start, no exception is raised and the schedule estimate is used.

    A process that cannot create more threads still gets headers. The unstarted fetch is not left behind to wait on, so the
    second call also returns at once instead of waiting until the deadline. The deadline stays long and the calls run in a
    test thread, so any waiting shows up in the bounded join.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    caplog.set_level(logging.DEBUG, logger="macwinua")
    real_start = threading.Thread.start

    def refuse_to_start_fetch_thread(self: threading.Thread) -> None:
        if self.name == FETCH_THREAD_NAME:
            raise RuntimeError("can't start new thread")
        real_start(self)

    monkeypatch.setattr(threading.Thread, "start", refuse_to_start_fetch_thread)
    generator = _generator.HeaderGenerator()
    user_agents: list[str] = []
    calls = threading.Thread(target=lambda: user_agents.extend(generator.user_agent("mac") for _ in range(2)), daemon=True)

    calls.start()
    calls.join(JOIN_TIMEOUT_SECONDS)

    assert not calls.is_alive(), f"calls after the failed thread start did not return within {JOIN_TIMEOUT_SECONDS} seconds"
    assert user_agents == [MAC_USER_AGENT_157] * 2, f"did not return the estimate 157 when the thread cannot start: {user_agents}"
    assert not fake_api.requests, f"there is no fetch thread, but requests went to the API: {len(fake_api.requests)} requests"
    assert caplog.records, "did not log why the thread could not start"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"there are log records at WARNING or above: {loud}"
    estimated = [message for message in caplog.messages if "estimate" in message]
    assert estimated, f"did not log that it falls back to the schedule estimate: {caplog.messages}"


@pytest.mark.usefixtures("online")
def test_generator_does_not_deadlock_when_log_handler_calls_again() -> None:
    """R-078: Nothing hangs when a user log handler that receives the library's DEBUG log calls the same `ua` again.

    The test takes the log path that records why the fetch thread could not start. The handler calls once in the same
    thread and once in another thread. A hang would never clear, so the test runs in a new process, and going past the
    bound counts as a failure.
    """
    result = run_probe(LOG_REENTRY_PROBE, stuck="process whose log handler called the same ua again; it hangs on the fetch lock")

    assert result.returncode == 0, f"probe failed (exit code {result.returncode}):\n{result.stdout}{result.stderr}"
    printed = [line.split(")")[0] for line in result.stdout.splitlines()]
    expected = ["Mozilla/5.0 (Windows NT 10.0; Win64; x64", "Mozilla/5.0 (Windows NT 10.0; Win64; x64"]
    assert printed == [*expected, "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7"], (
        f"the handler's two calls and the first call did not return win, win, and mac UAs in that order: {result.stdout!r}"
    )


@pytest.mark.usefixtures("online")
def test_generator_log_handler_in_fetch_thread_does_not_delay_first_answer(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R-091: The first call gets the API value even when a handler of a fetch thread DEBUG log calls the same generator.

    The handler's call runs inside the fetch thread. If that call waited for its own fetch, the fetch would become overdue
    and the first call would fall back to the schedule estimate after the deadline. The handler's call must answer at once
    without waiting. The deadline is the library's 2 seconds.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 2.0)
    generator = _generator.HeaderGenerator()
    calls_again = [generator]
    answers_in_fetch_thread: list[str] = []

    class CallAgainFromFetchThread(logging.Handler):
        """Call the same generator again, only on the first log record received in the fetch thread."""

        def emit(self, record: logging.LogRecord) -> None:
            if threading.current_thread().name == FETCH_THREAD_NAME and calls_again:
                answers_in_fetch_thread.append(calls_again.pop().user_agent("mac"))

    caplog.set_level(logging.DEBUG, logger="macwinua")
    logger = logging.getLogger("macwinua")
    handler = CallAgainFromFetchThread()
    logger.addHandler(handler)
    try:
        first = generator.user_agent("mac")
    finally:
        logger.removeHandler(handler)

    assert answers_in_fetch_thread == [MAC_USER_AGENT_157], (
        f"the handler call in the fetch thread did not return the estimate 157 without waiting: {answers_in_fetch_thread}"
    )
    assert first == MAC_USER_AGENT_158, (
        f"the handler's call held up the fetch, so the first call did not get the API's 158: {first}"
    )
    assert len(fake_api.requests) == 1, f"requests other than the one fetch went to the API: {len(fake_api.requests)} requests"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no SIGALRM or setitimer")
@pytest.mark.usefixtures("online")
def test_generator_does_not_deadlock_when_signal_handler_calls_again(tmp_path: pathlib.Path) -> None:
    """R-078: Nothing hangs when a signal handler that runs during a main thread call calls the same generator again.

    As with no network, the first fetch fails and the generator is in backoff. The test calls it over and over and sends a
    signal every 0.5 milliseconds. A hang would never clear, so the test runs in a new process, and going past the bound
    counts as a failure.
    """
    result = run_probe(
        SIGNAL_REENTRY_PROBE,
        str(tmp_path),
        stuck="process whose signal handler called the same generator again; it hangs on the fetch lock",
    )

    assert result.returncode == 0, f"probe failed (exit code {result.returncode}):\n{result.stdout}{result.stderr}"
    handled = int(result.stdout.split()[1])
    assert handled > 0, f"the signal handler never called the generator, so no reentrant path was set up: {result.stdout!r}"


@pytest.mark.usefixtures("online")
def test_generator_recovers_when_fetch_thread_raises_unexpected_error(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """After an unexpected error in the fetch thread, the call returns the schedule estimate and later calls are not held up.

    The connection raises a `RuntimeError`, which is not a network error, once. A call after the 10-minute backoff fetches
    again and gets the API value. An error that escapes the thread prints to stderr, so there must be none, and logs must
    be DEBUG only.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    clock = [CACHE_NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    caplog.set_level(logging.DEBUG, logger="macwinua")
    real_open = urllib.request.OpenerDirector.open
    raised: list[str] = []

    def open_failing_once(self: urllib.request.OpenerDirector, *args: Any, **kwargs: Any) -> Any:
        if not raised:
            raised.append("unexpected error while connecting")
            raise RuntimeError(raised[0])
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", open_failing_once)
    generator = _generator.HeaderGenerator()

    during_error = generator.user_agent("mac")
    unfinished = join_fetch_threads()
    clock[0] = CACHE_NOW + datetime.timedelta(minutes=10)
    after_error = generator.user_agent("mac")

    assert raised, "the path where the connection raises an error was not taken"
    assert during_error == MAC_USER_AGENT_157, (
        f"did not return the schedule estimate 157 when the fetch thread raised an error: {during_error}"
    )
    assert not unfinished, f"the fetch thread that raised an error did not end: {unfinished}"
    assert after_error == MAC_USER_AGENT_158, (
        f"the call after the error did not fetch again and get the API value 158: {after_error}"
    )
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"there are log records at WARNING or above: {loud}"


@pytest.mark.skipif(sys.platform != "linux", reason="forking a process with running threads can be tested safely only on Linux")
@pytest.mark.filterwarnings("ignore:.*use of fork:DeprecationWarning")
@pytest.mark.usefixtures("online")
def test_generator_survives_fork_during_fetch(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-081: In a child forked while a fetch runs in the background, the generator answers without hanging.

    The parent's fetch is held at the gate and is overdue. The child has no such fetch thread, so its call gets an answer
    only by starting a new fetch without being held by the backoff that fetch set.
    The fake API holds only the first request and answers the next one at once. The child exits with 0 when it gets the
    API's 158. On macOS, forking a process with running threads can kill the child inside a system library, so this runs
    only on Linux.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [CannedResponse(SERVING_BODY), CannedResponse(SERVING_BODY, ignores_gate=True)]
    fake_api.gate.clear()
    generator = _generator.HeaderGenerator()
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    before_fork = generator.user_agent("mac")
    fetch_in_progress = fake_api.wait_for_requests(1)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)

    child = os.fork()
    if child == 0:
        # The child never returns to the test runner. It always exits here.
        code = 1
        try:
            if generator.user_agent("mac") == MAC_USER_AGENT_158:
                code = 0
        finally:
            os._exit(code)
    status = None
    give_up_at = time.monotonic() + 30.0
    while status is None and time.monotonic() < give_up_at:
        finished, wait_status = os.waitpid(child, os.WNOHANG)
        if finished == child:
            status = wait_status
        else:
            time.sleep(0.05)
    if status is None:
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)

    assert before_fork == MAC_USER_AGENT_157, f"the fetch held at the gate answered within deadline 0: {before_fork}"
    assert fetch_in_progress, "the parent's fetch did not reach the fake API, so the fork did not happen during a fetch"
    assert status is not None, "the child did not finish within 30 seconds and was killed; its call hung"
    assert os.waitstatus_to_exitcode(status) == 0, (
        f"the generator in the child did not return the API's 158: exit code {os.waitstatus_to_exitcode(status)}"
    )


@pytest.mark.usefixtures("online")
def test_generator_offline_env_makes_no_request(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, isolated_home: pathlib.Path
) -> None:
    """With `MACWINUA_OFFLINE` set, no API request or cache file is made, and the major comes from the schedule and date only.

    The variable is read on every call. Setting it after the instance is created takes effect, and unsetting it makes the
    instance ask the API again. Setting it again gives the schedule estimate 157, even though 158 was fetched from the API
    in between, remembered, and written to the cache. In the other direction, an instance created with the variable set
    asks the API when the variable is unset at call time.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    generator = _generator.HeaderGenerator(cache_dir=tmp_path)

    monkeypatch.setenv("MACWINUA_OFFLINE", "1")
    offline = generator.user_agent("mac")
    requests_while_offline = len(fake_api.requests)
    files_while_offline = [*tmp_path.rglob("*"), *isolated_home.rglob("*")]
    monkeypatch.delenv("MACWINUA_OFFLINE")
    online_again = generator.user_agent("mac")
    monkeypatch.setenv("MACWINUA_OFFLINE", "1")
    offline_again = generator.user_agent("mac")
    requests_before_made_offline = len(fake_api.requests)
    made_offline = _generator.HeaderGenerator(cache_dir=tmp_path / "made-offline")
    monkeypatch.delenv("MACWINUA_OFFLINE")
    online_after_made_offline = made_offline.user_agent("mac")

    assert offline == MAC_USER_AGENT_157, (
        f"with the offline variable set, the result is not the 2026-11-20 schedule estimate 157: {offline}"
    )
    assert requests_while_offline == 0, (
        f"the offline variable is set, but requests went to the API: {requests_while_offline} requests"
    )
    assert not files_while_offline, f"the offline variable is set, but a cache file or directory appeared: {files_while_offline}"
    assert online_again == MAC_USER_AGENT_158, (
        f"did not use the API's dominant major 158 after the variable was unset: {online_again}"
    )
    assert offline_again == MAC_USER_AGENT_157, (
        f"the variable is set again, but the remembered API value was used: {offline_again}"
    )
    assert requests_before_made_offline == 1, (
        f"requests other than the one while the variable was unset went to the API: {requests_before_made_offline} requests"
    )
    assert online_after_made_offline == MAC_USER_AGENT_158, (
        f"an instance created with the variable set did not use the API's 158 once it was unset: {online_after_made_offline}"
    )
    assert len(fake_api.requests) == 2, (
        f"an instance created with the variable set did not ask the API exactly once after it was unset: {len(fake_api.requests)}"
    )


def test_generator_uses_current_date_at_each_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """An existing generator decides the major from the current date on every call.

    The major keeps up in a long-running process.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    generator = _generator.HeaderGenerator(offline=True)

    before = generator.user_agent("mac")
    monkeypatch.setattr(_generator, "_today", lambda: datetime.date(2026, 11, 24))
    after = generator.user_agent("mac")

    assert "Chrome/157.0.0.0" in before, f"major for 2026-11-20 differs (expected 157): {before}"
    assert "Chrome/158.0.0.0" in after, f"major after the date changed to 2026-11-24 differs (expected 158): {after}"


def test_generator_rejects_version_outside_three_majors(monkeypatch: pytest.MonkeyPatch) -> None:
    """The version accepts only the current major and the two below it, which on 2026-11-29 are 158, 157, and 156.

    Any other version is rejected with the allowed values.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    for version in (156, 157, 158):
        expected = MAC_USER_AGENT_158.replace("Chrome/158.0.0.0", f"Chrome/{version}.0.0.0")
        assert generator.user_agent("mac", version=version) == expected, f"did not use {version}, which is in the allowed range"
    for version in (155, 159):
        for call in (generator.user_agent, generator.get_headers):
            with pytest.raises(_chrome.UAError) as caught:
                call("mac", version=version)
            assert_value_error(caught.value)
            message = str(caught.value)
            assert all(allowed in message for allowed in ("156", "157", "158")), (
                f"error does not list the allowed values: {message}"
            )


@pytest.mark.parametrize(
    ("version", "received"),
    [
        pytest.param("158", "'158' (str)", id="str"),
        pytest.param(158.0, "158.0 (float)", id="float"),
        pytest.param(True, "True (bool)", id="bool"),
    ],
)
def test_generator_rejects_non_int_version(version: Any, received: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The version accepts only integers. A numeric string, an equal float, or a bool is rejected as not an integer.

    The message shows the value given and its type name, to tell apart values that look alike, such as `158` and `'158'`.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    for call in (generator.user_agent, generator.get_headers):
        with pytest.raises(_chrome.UAError) as caught:
            call("mac", version=version)
        assert_value_error(caught.value)
        assert "integer" in str(caught.value), f"error does not say the version must be an integer: {caught.value}"
        assert received in str(caught.value), f"error does not show the value given and its type name {received}: {caught.value}"


@pytest.mark.parametrize(
    "platform",
    [
        pytest.param("linux", id="other-os"),
        pytest.param("Mac", id="wrong-case"),
        pytest.param("", id="empty"),
        pytest.param(["mac"], id="list"),
    ],
)
def test_generator_rejects_unknown_platform(platform: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The platform accepts only `mac` and `win`. Any other value is rejected with the allowed values."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    for call in (generator.user_agent, generator.get_headers):
        with pytest.raises(_chrome.UAError) as caught:
            call(platform)
        assert_value_error(caught.value)
        message = str(caught.value)
        assert "mac" in message and "win" in message, f"error does not list the allowed values: {message}"


@pytest.mark.parametrize(
    ("method", "contract"),
    [
        pytest.param(
            "__init__",
            [
                ("self", inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.empty),
                ("offline", inspect.Parameter.KEYWORD_ONLY, False),
                ("cache_dir", inspect.Parameter.KEYWORD_ONLY, None),
                ("cache_ttl", inspect.Parameter.KEYWORD_ONLY, datetime.timedelta(hours=24)),
            ],
            id="init",
        ),
        pytest.param(
            "get_headers",
            [
                ("self", inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.empty),
                ("platform", inspect.Parameter.POSITIONAL_OR_KEYWORD, None),
                ("version", inspect.Parameter.POSITIONAL_OR_KEYWORD, None),
                ("extra_headers", inspect.Parameter.POSITIONAL_OR_KEYWORD, None),
            ],
            id="get_headers",
        ),
        pytest.param(
            "user_agent",
            [
                ("self", inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.empty),
                ("platform", inspect.Parameter.POSITIONAL_OR_KEYWORD, None),
                ("version", inspect.Parameter.POSITIONAL_OR_KEYWORD, None),
            ],
            id="user_agent",
        ),
    ],
)
def test_r007_public_method_signatures_match_1_0_contract(method: str, contract: list[tuple[str, Any, Any]]) -> None:
    """R-007: Public methods take only named parameters, with no `*args` or `**kwargs`.

    The names, kinds, and defaults match the 1.0 contract. The constructor takes every setting as keyword-only.
    """
    parameters = inspect.signature(getattr(_generator.HeaderGenerator, method)).parameters.values()

    actual = [(parameter.name, parameter.kind, parameter.default) for parameter in parameters]
    assert actual == contract, f"parameters of {method} differ from the contract: {actual}"


@pytest.mark.parametrize(
    ("chosen", "user_agent", "platform_name"),
    [
        pytest.param("mac", MAC_USER_AGENT_158, '"macOS"', id="mac"),
        pytest.param("win", WIN_USER_AGENT_158, '"Windows"', id="win"),
    ],
)
def test_generator_random_platform_uses_injected_chooser(
    chosen: _chrome.Platform, user_agent: str, platform_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a platform, one of mac and win is picked and its values are produced. Replacing the chooser covers both."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    offered: list[list[str]] = []

    def choose(candidates: Sequence[_chrome.Platform]) -> _chrome.Platform:
        offered.append(sorted(candidates))
        return chosen

    monkeypatch.setattr(_generator, "_choose_platform", choose)
    generator = _generator.HeaderGenerator(offline=True)

    lone_user_agent = generator.user_agent()
    headers = generator.get_headers()

    assert offered == [["mac", "win"], ["mac", "win"]], f"calls did not each offer mac and win as candidates: {offered}"
    assert lone_user_agent == user_agent, f"UA is not for the chosen platform {chosen}: {lone_user_agent}"
    assert headers["User-Agent"] == user_agent, (
        f"UA in the headers is not for the chosen platform {chosen}: {headers['User-Agent']}"
    )
    assert headers["sec-ch-ua-platform"] == platform_name, (
        f"platform name in the headers is not for the chosen platform {chosen}: {headers['sec-ch-ua-platform']}"
    )


def test_generator_default_chooser_picks_known_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a replaced chooser, a call without a platform produces only mac or win values. The default chooser really runs."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    user_agents = {generator.user_agent() for _ in range(20)}

    assert user_agents <= {MAC_USER_AGENT_158, WIN_USER_AGENT_158}, (
        f"some UAs from the default chooser are not mac or win UAs: {sorted(user_agents)}"
    )


def test_today_is_utc_date(monkeypatch: pytest.MonkeyPatch) -> None:
    """Today's date comes from UTC, whatever the computer's local date is.

    Early morning in Korea is still the day before in UTC.
    """
    frozen = types.SimpleNamespace(datetime=KoreaClock, date=KoreaCalendar, UTC=datetime.UTC)
    monkeypatch.setattr(_generator, "datetime", frozen)

    today = _generator._today()

    assert today == datetime.date(2026, 11, 29), f"date is not the UTC date 2026-11-29 (the local date is 2026-11-30): {today}"
