"""Test the parts that touch the outside of the package (API fetch, logging setup). Only tests marked `live` call the real API."""

import dataclasses
import datetime
import importlib.metadata
import json
import logging
import os
import pathlib
import subprocess
import sys
import threading
import tracemalloc
import urllib.error
import urllib.request
from typing import Any

import pytest

from macwinua import _adapters, _chrome, _generator
from tests._support import RELEASES_PATH, ROOT, CannedResponse, FakeVersionHistoryApi, join_fetch_threads

FIRST_PAGE_TARGET = f"{RELEASES_PATH}?filter=endtime=none&pageSize=100"
# Fixed moment used as "now" when compared with the fetch time in the cache.
NOW = datetime.datetime(2026, 11, 20, 12, 0, tzinfo=datetime.UTC)
ONE_DAY = datetime.timedelta(hours=24)
# In a new process, intercept the after-fork function registration, import the
# outer layer, and print whether the reset function was registered for the child.
# Standard library modules also register their own functions on import, so
# check only whether one of the registrations holds the reset function.
FORK_HOOK_PROBE = """
import os

registered = []
os.register_at_fork = lambda **hooks: registered.append(hooks)
import macwinua._adapters as adapters

print(any(hooks == {"after_in_child": adapters._reset_after_fork} for hooks in registered))
"""


def page(major: int, next_cursor: str) -> CannedResponse:
    """Build one API response page with one release and a next-page token. An empty token marks the last page."""
    release = {"version": f"{major}.0.1.1", "fraction": 0.1, "fractionGroup": "1", "pinnable": False}
    return CannedResponse(json.dumps({"releases": [release], "nextPageToken": next_cursor}).encode())


def test_package_logger_has_null_handler() -> None:
    """The package logger has a handler that does nothing, so logs do not leak to stderr for a user without logging setup."""
    handlers = logging.getLogger("macwinua").handlers

    assert any(isinstance(handler, logging.NullHandler) for handler in handlers), f"no NullHandler: {handlers}"


def test_r016_package_version_falls_back_when_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-016: In a source tree without install metadata, the version falls back to `0+unknown` without raising.

    The public entry point calls this function on import, so an exception here would make the package import fail.
    """

    def not_installed(distribution_name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(distribution_name)

    monkeypatch.setattr(importlib.metadata, "version", not_installed)

    version = _adapters.package_version()

    assert version == "0+unknown", f"not the fallback version for missing install metadata: {version!r}"


@pytest.mark.parametrize(
    ("pages", "targets", "majors"),
    [
        # The token characters `+`, `/`, and `=` have meaning in a query string, so they are sent percent-encoded.
        pytest.param(
            [page(150, "a+b/c=="), page(151, "")],
            [FIRST_PAGE_TARGET, f"{FIRST_PAGE_TARGET}&pageToken=a%2Bb%2Fc%3D%3D"],
            [150, 151],
            id="two-pages",
        ),
        # Even when all seven pages say there is a next page, ask for only five.
        pytest.param(
            [page(150 + index, f"p{index + 2}") for index in range(7)],
            [
                FIRST_PAGE_TARGET,
                f"{FIRST_PAGE_TARGET}&pageToken=p2",
                f"{FIRST_PAGE_TARGET}&pageToken=p3",
                f"{FIRST_PAGE_TARGET}&pageToken=p4",
                f"{FIRST_PAGE_TARGET}&pageToken=p5",
            ],
            [150, 151, 152, 153, 154],
            id="stops-after-five-pages",
        ),
    ],
)
def test_follows_next_page_token_up_to_five_pages(
    pages: list[CannedResponse], targets: list[str], majors: list[int], fake_api: FakeVersionHistoryApi
) -> None:
    """Follow next-page tokens and collect the releases of every page. Stop at five pages even when tokens keep coming."""
    fake_api.responses = pages

    releases = _adapters.fetch_serving_releases()

    requested = [request.target for request in fake_api.requests]
    assert requested == targets, f"the path and query of the per-page requests differ: {requested}"
    collected = [release.major for release in releases]
    assert collected == majors, f"did not collect the releases of the requested pages in order: {collected}"


def test_accepts_response_body_of_exactly_one_mebibyte(fake_api: FakeVersionHistoryApi) -> None:
    """A response body of exactly the 1 MiB limit is accepted. Only a body over the limit, by even one byte, fails."""
    body = page(158, "").body
    fake_api.responses = [CannedResponse(body + b" " * (1024 * 1024 - len(body)))]

    releases = _adapters.fetch_serving_releases()

    assert len(fake_api.responses[0].body) == 1024 * 1024, f"the test body is not 1 MiB: {len(fake_api.responses[0].body)} bytes"
    collected = [release.major for release in releases]
    assert collected == [158], f"did not read the release from a body of exactly 1 MiB: {collected}"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(b'{"releases": ' + b"[" * 32 + b"]" * 32 + b"}", id="one-level-over-limit"),
        # An escaped quote does not end a string, so the brackets after it are still inside the string. Closing brackets inside
        # strings must not lower the count, or they would hide the real nesting.
        pytest.param(b'{"releases": ' + b'["\\"]]", ' * 40 + b"[]" + b"]" * 40 + b"}", id="hidden-after-escape"),
    ],
)
def test_r109_fetch_rejects_response_nested_too_deep(body: bytes, fake_api: FakeVersionHistoryApi) -> None:
    """R-109: A response nested deeper than 32 levels fails with `ValueError` before the JSON parser reads it.

    On Python 3.12 and 3.13 the parser recurses once per level in C, so a deep body under the 1 MiB limit overflows a 1 MiB thread
    stack and kills the process instead of raising `RecursionError`.
    """
    fake_api.responses = [CannedResponse(body)]

    with pytest.raises(ValueError, match="nested deeper than 32"):
        _adapters.fetch_serving_releases()


def test_r109_depth_check_and_parser_read_the_same_text(fake_api: FakeVersionHistoryApi) -> None:
    """R-109: The JSON parser reads the text that the depth check counted, not the raw bytes.

    U+2200 in UTF-32 is the bytes 00 00 22 00, and 22 is a quote in UTF-8. Read as UTF-8, only the first bracket counts: that
    byte closes the first string early, and the next quote opens one that never ends and holds every other bracket. Given the
    raw bytes, the parser would read them as UTF-32, where the body nests 100,000 levels deep. Given the counted text, it stops
    at the first character.
    """
    body = ('["\u2200", ' + "[" * 100_000 + "]" * 100_000 + "]").encode("utf-32-be")
    fake_api.responses = [CannedResponse(body)]

    with pytest.raises(json.JSONDecodeError):
        _adapters.fetch_serving_releases()


def test_r109_fetch_reads_response_nested_to_limit_with_brackets_in_strings(fake_api: FakeVersionHistoryApi) -> None:
    """R-109: A response nested exactly 32 levels deep is read, and brackets inside strings do not count toward the depth."""
    release = {"version": "158.0.1.1", "fraction": 1, "fractionGroup": "1", "pinnable": False, "note": "[{" * 100}
    padding = "[" * 31 + "]" * 31
    fake_api.responses = [CannedResponse(f'{{"releases": [{json.dumps(release)}], "padding": {padding}}}'.encode())]

    releases = _adapters.fetch_serving_releases()

    collected = [release.major for release in releases]
    assert collected == [158], f"did not read the release from a body nested exactly 32 levels deep: {collected}"


def test_r113_fetch_reads_utf8_response_with_byte_order_mark(fake_api: FakeVersionHistoryApi) -> None:
    """R-113: A UTF-8 response that starts with a byte order mark is read, as 1.0.0 read it. JSON lets parsers ignore the mark."""
    fake_api.responses = [CannedResponse(b"\xef\xbb\xbf" + page(158, "").body)]

    releases = _adapters.fetch_serving_releases()

    collected = [release.major for release in releases]
    assert collected == [158], f"did not read the release from a UTF-8 body with a byte order mark: {collected}"


def test_r116_depth_check_keeps_memory_small_on_string_of_escapes() -> None:
    """R-116: Checking a 1 MiB body that is one string of escapes stays within a few MiB of memory.

    The pattern that skips a string kept backtracking state for every escape, so such a body took about 80 MB.
    """
    body = b'["' + b"\\n" * (512 * 1024 - 2) + b'"]'
    # A run started with `-X tracemalloc` already traces. Leave that tracing on, and count only what this check adds.
    tracing_before = tracemalloc.is_tracing()

    if not tracing_before:
        tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        before, _ = tracemalloc.get_traced_memory()
        _adapters._parse_json(body)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        if not tracing_before:
            tracemalloc.stop()

    assert peak - before < 8 * 1024 * 1024, f"checking a {len(body)}-byte body took {peak - before} more bytes at its peak"


def test_r037_fetch_closes_http_error_response_before_raising(fake_api: FakeVersionHistoryApi) -> None:
    """R-037: When the API answers with an HTTP error, the fetch closes that error response before raising."""
    fake_api.responses = [CannedResponse(b"{}", status=500)]

    with pytest.raises(urllib.error.HTTPError) as caught:
        _adapters.fetch_serving_releases()

    assert caught.value.closed, "raised the HTTP 500 error response without closing it"


def test_api_request_socket_timeout_is_two_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Connecting and reading each give up after 2 seconds per API request. Other tests replace this value, so it is checked here.

    To send no real request, a fake replaces the request opener: it
    records the timeout it receives and raises a connection failure.
    """
    received: list[object] = []

    def refuse_and_record(self: urllib.request.OpenerDirector, fullurl: Any, data: Any = None, timeout: Any = None) -> Any:
        received.append(timeout)
        raise OSError("request sending is disabled")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse_and_record)

    with pytest.raises(OSError):
        _adapters.fetch_serving_releases()

    assert received == [2.0], f"the socket timeout of the API request is not 2.0 seconds: {received}"


def test_adapters_registers_fork_reset_on_import() -> None:
    """On import, the outer layer registers a reset function with the operating system to run in a child process created by fork.

    Without the registration, a child forked during a fetch waits for a lock nobody
    releases. A registration cannot be undone, so the check runs in a new process.
    """
    result = subprocess.run(
        [sys.executable, "-B", "-c", FORK_HOOK_PROBE],
        cwd=ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, f"the probe failed (exit code {result.returncode}):\n{result.stdout}{result.stderr}"
    assert result.stdout.strip() == "True", f"did not register the after-fork reset function on import: {result.stdout!r}"


def test_fetch_deadline_is_two_seconds() -> None:
    """A call asking for the major waits at most 2 seconds for the API. Other tests replace this value, so it is checked here."""
    assert _adapters._FETCH_DEADLINE_SECONDS == 2.0, f"the fetch deadline is not 2.0 seconds: {_adapters._FETCH_DEADLINE_SECONDS}"


def test_r009_reads_cache_once(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    """R-009: Deciding the major reads the cache file once, and the next call uses the memo instead of reading the file again."""
    monkeypatch.setattr(_adapters, "_now", lambda: NOW)
    cache_file = tmp_path / "chrome-stable-major.json"
    cache_file.write_text('{"schema": 1, "major": 156, "fetched_at": "2026-11-20T11:00:00+00:00"}', encoding="utf-8")
    reads: list[pathlib.Path] = []
    real_open = os.open

    def counting_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if pathlib.Path(path) == cache_file:
            reads.append(cache_file)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", counting_open)
    source = _adapters.LiveMajorSource(tmp_path, ONE_DAY)

    first = source.current_major()
    reads_in_first_call = list(reads)
    second = source.current_major()

    assert (first, second) == (156, 156), f"did not use major 156 from the cache fetched an hour ago: {first}, {second}"
    assert reads_in_first_call == [cache_file], f"the first call did not read the cache file exactly once: {reads_in_first_call}"
    assert reads == [cache_file], f"the next call read the cache file again instead of using the memo: {reads}"


def test_reads_cache_file_of_exactly_four_kibibytes(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A cache file of exactly the 4 KiB limit is read and used. Only a larger file is ignored in favor of asking the API.

    The content records major 156 fetched an hour ago and is padded with spaces to exactly 4096 bytes. If the file were ignored,
    the result would be 158 from the fake API.
    """
    monkeypatch.setattr(_adapters, "_now", lambda: NOW)
    body = b'{"schema": 1, "major": 156, "fetched_at": "2026-11-20T11:00:00+00:00"}'
    content = body + b" " * (4096 - len(body))
    (tmp_path / "chrome-stable-major.json").write_bytes(content)
    source = _adapters.LiveMajorSource(tmp_path, ONE_DAY)

    major = source.current_major()

    assert len(content) == 4096, f"the test cache content is not 4096 bytes: {len(content)} bytes"
    assert major == 156, f"did not use major 156 from a cache of exactly 4 KiB: {major}"
    assert not fake_api.requests, f"asked the API despite a cache of exactly 4 KiB: {len(fake_api.requests)} requests"


def test_cache_write_failure_does_not_raise(
    fake_api: FakeVersionHistoryApi, tmp_path: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    """When the cache directory cannot be created, the cache write fails without raising and the major from the API comes back.

    The reason for the failure goes only to the DEBUG log.
    """
    blocker = tmp_path / "not-a-directory"
    blocker.write_bytes(b"")
    caplog.set_level(logging.DEBUG, logger="macwinua")
    source = _adapters.LiveMajorSource(blocker / "cache", ONE_DAY)

    major = source.current_major()

    assert major == 158, f"did not return the API dominant major 158 when the cache could not be written: {major}"
    assert len(fake_api.requests) == 1, f"did not ask the API exactly once: {len(fake_api.requests)} requests"
    explained = [message for message in caplog.messages if "cache" in message]
    assert explained, f"did not log why the cache could not be written: {caplog.messages}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"there are logs at WARNING or above: {loud}"


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("bad\0dir", id="nul"),
        pytest.param("bad\ud800dir", id="lone-surrogate"),
    ],
)
def test_r061_write_cache_does_not_raise_for_unusable_path(name: str, tmp_path: pathlib.Path) -> None:
    """R-061: A cache write ends without raising even when the cache path has a NUL or a lone surrogate.

    Creating a directory with such a path raises `ValueError` (including `UnicodeEncodeError`) instead of `OSError`.
    """
    try:
        _adapters._write_cache(tmp_path / name / "chrome-stable-major.json", _adapters._FetchedMajor(158, NOW))
    except ValueError as error:
        pytest.fail(f"the cache write raised for an unusable cache path: {error!r}")


@pytest.mark.parametrize(
    ("value", "offline"),
    [
        pytest.param("1", True, id="1"),
        pytest.param("true", True, id="true"),
        pytest.param("yes", True, id="yes"),
        pytest.param("on", True, id="on"),
        pytest.param("TRUE", True, id="upper-true"),
        pytest.param("Yes", True, id="capital-yes"),
        pytest.param("oN", True, id="mixed-on"),
        pytest.param(" 1", True, id="leading-space"),
        pytest.param("true ", True, id="trailing-space"),
        pytest.param("\tYes\n", True, id="tab-and-newline"),
        pytest.param(None, False, id="unset"),
        pytest.param("", False, id="empty"),
        pytest.param("0", False, id="0"),
        pytest.param("false", False, id="false"),
        pytest.param("no", False, id="no"),
        pytest.param("off", False, id="off"),
        pytest.param("2", False, id="2"),
        pytest.param("y", False, id="y"),
        pytest.param("enabled", False, id="enabled"),
    ],
)
def test_offline_env_accepts_only_truthy_words(value: str | None, offline: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """The offline environment variable is on only for `1`, `true`, `yes`, and `on`, ignoring case and surrounding whitespace.

    Any other value, or an unset variable, means off.
    """
    if value is None:
        monkeypatch.delenv("MACWINUA_OFFLINE")
    else:
        monkeypatch.setenv("MACWINUA_OFFLINE", value)

    assert _adapters.offline_from_env() is offline, f"the offline check is not {offline} for MACWINUA_OFFLINE={value!r}"


@pytest.mark.parametrize(
    ("platform", "environment", "expected"),
    [
        # `{root}` in a variable value becomes the temporary directory of the test. The expected value is a path relative to that
        # directory, and the home is `home` under it.
        pytest.param("darwin", {}, "home/Library/Caches/macwinua", id="darwin"),
        pytest.param("win32", {"LOCALAPPDATA": "{root}/local"}, "local/macwinua/Cache", id="win32-with-localappdata"),
        pytest.param("win32", {}, "home/AppData/Local/macwinua/Cache", id="win32-without-localappdata"),
        # As with XDG, a value that is not an absolute path counts as unset.
        pytest.param("win32", {"LOCALAPPDATA": "local"}, "home/AppData/Local/macwinua/Cache", id="win32-localappdata-relative"),
        pytest.param("linux", {"XDG_CACHE_HOME": "{root}/xdg"}, "xdg/macwinua", id="linux-xdg-absolute"),
        # The XDG specification says to ignore a value that is not an absolute path.
        pytest.param("linux", {"XDG_CACHE_HOME": "xdg"}, "home/.cache/macwinua", id="linux-xdg-relative"),
        pytest.param("linux", {}, "home/.cache/macwinua", id="linux-without-xdg"),
    ],
)
def test_default_cache_dir_follows_os_convention(
    platform: str, environment: dict[str, str], expected: str, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The default cache directory follows the user cache convention of each operating system. Computing it creates nothing."""
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    for name in ("LOCALAPPDATA", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value.format(root=tmp_path))

    cache_dir = _adapters.default_cache_dir(platform)

    assert cache_dir == tmp_path.joinpath(*expected.split("/")), (
        f"the default cache directory on {platform} does not follow the convention: {cache_dir}"
    )
    assert not list(tmp_path.iterdir()), f"computing the path created a file or directory: {list(tmp_path.iterdir())}"


@pytest.mark.parametrize("platform", ["darwin", "win32", "linux"])
def test_default_cache_dir_is_unknown_without_home(platform: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """When the home directory cannot be determined, the default cache directory is `None` and nothing raises."""

    def unknown_home(cls: type[pathlib.Path]) -> pathlib.Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(pathlib.Path, "home", classmethod(unknown_home))
    for name in ("LOCALAPPDATA", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)

    cache_dir = _adapters.default_cache_dir(platform)

    assert cache_dir is None, f"returned a default cache directory without a known home: {cache_dir}"


@pytest.mark.usefixtures("unhurried")
def test_source_skips_file_cache_when_default_cache_dir_is_unknown(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a known default cache directory, the source skips the file cache and returns the API major without raising."""
    monkeypatch.setattr(_adapters, "default_cache_dir", lambda platform: None)
    source = _adapters.LiveMajorSource(None, ONE_DAY)

    major = source.current_major()

    assert major == 158, f"did not return the API dominant major 158 without a usable file cache: {major}"


@pytest.mark.usefixtures("unhurried")
def test_after_fork_hook_resets_fetch_state(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-081: The after-fork reset in the child gives each live source a new unlocked lock and clears its in-flight marker.

    A fork copies only the calling thread into the child. The lock, the state, and the in-flight
    marker are copied as they were while another thread was in the locked section, so without
    the reset, a call in the child waits for a lock nobody releases or a fetch that never ends.
    The reset also clears the backoff that the in-flight fetch started when it
    became overdue, because the child has no such fetch to lift it by succeeding.
    Without a real fork, the test holds a call from another thread inside the locked section to build that state, calls the reset
    function, and checks that a later call starts a new fetch and gets an answer.
    """
    fake_api.responses = [page(158, ""), dataclasses.replace(page(158, ""), ignores_gate=True)]
    fake_api.gate.clear()
    source = _adapters.LiveMajorSource(None, ONE_DAY)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    before_fork = source.current_major()
    fetch_in_progress = fake_api.wait_for_requests(1)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    # Hold the call at the moment it asks for the current time inside the
    # locked section. A forked child has no thread to finish that call.
    real_now = _adapters._now
    inside, let_go = threading.Event(), threading.Event()

    def now_held_inside_lock() -> datetime.datetime:
        if threading.current_thread() is holder:
            inside.set()
            let_go.wait(5.0)
        return real_now()

    monkeypatch.setattr(_adapters, "_now", now_held_inside_lock)
    holder = threading.Thread(target=source.current_major, daemon=True)
    answers: list[int | None] = []
    call = threading.Thread(target=lambda: answers.append(source.current_major()), daemon=True)
    holder.start()
    try:
        assert inside.wait(5.0), "the call from another thread did not enter the locked section"
        _adapters._reset_after_fork()
        call.start()
        call.join(5.0)
    finally:
        let_go.set()
        holder.join(5.0)

    assert before_fork is None, f"a fetch blocked at the gate gave an answer with a deadline of 0: {before_fork}"
    assert fetch_in_progress, "the first fetch did not reach the fake API, so no in-flight state was built"
    assert answers == [158], f"the call after the reset did not start a new fetch and get 158 from the API: {answers}"


@pytest.mark.usefixtures("unhurried")
def test_after_fork_hook_keeps_failure_suppression_set_later_by_another_source(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-087: When a failure of another source later replaced the backoff of an overdue fetch, the after-fork reset keeps it.

    The fetch of the first source is blocked at the gate, becomes overdue, and starts a backoff. When that backoff has expired
    11 minutes later, the fetch of a second source using the same cache file fails and starts a new backoff. That failure backoff
    must stay live in the child, so the reset clears the backoff only when the first fetch started it.
    While the overdue fetch runs, only a fetch that started before it became overdue can still fail. The test builds that state
    by clearing the record of overdue fetches before the second source calls.
    """
    clock = [NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    failure = CannedResponse(b'{"error": {"code": 500, "status": "INTERNAL"}}', status=500, ignores_gate=True)
    fake_api.responses = [page(158, ""), failure]
    fake_api.gate.clear()
    cache_file = tmp_path / _adapters._CACHE_FILE_NAME
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    overdue_source = _adapters.LiveMajorSource(tmp_path, ONE_DAY)
    overdue_source.current_major()
    fetch_waiting = fake_api.wait_for_requests(1)
    clock[0] = NOW + datetime.timedelta(minutes=11)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    # While the overdue fetch runs, no new fetch starts on the same cache file. A fetch of the second source that started
    # before the first one became overdue can still fail now, so clear the overdue mark to build that state.
    monkeypatch.setattr(_adapters, "_OVERDUE_RUNNING", {})
    _adapters.LiveMajorSource(tmp_path, ONE_DAY).current_major()
    failure_retry_at = _adapters._RETRY_AT.get(cache_file)

    _adapters._reset_after_fork()

    assert fetch_waiting, "the fetch of the first source did not reach the fake API, so no overdue fetch was built"
    assert failure_retry_at == clock[0] + datetime.timedelta(minutes=10), (
        f"the fetch of the second source failed but did not start a 10-minute backoff from then: {failure_retry_at}"
    )
    assert _adapters._RETRY_AT.get(cache_file) == failure_retry_at, (
        f"the after-fork reset cleared the failure backoff of another source: {_adapters._RETRY_AT.get(cache_file)}"
    )


@pytest.mark.usefixtures("unhurried")
def test_after_fork_hook_resets_reentry_mark_of_forking_thread(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-092: In a child forked inside a call, the forking thread calls again after the reset, starts a new fetch, and gets 158.

    The thread that called fork becomes the main thread of the child,
    and its mark of being inside a call to this source carries over.
    If a child forked inside a signal handler never returns from the handler (a server that starts workers, for example), the mark
    stays set forever, so every call in the child counts as a reentrant call and gives only the schedule estimate.
    Without a real fork, the test calls the reset function while the
    outer call waits for the fetch, then calls again on the same thread.
    """
    fake_api.responses = [page(158, ""), page(158, "")]
    source = _adapters.LiveMajorSource(None, ONE_DAY)
    calls_again = [source]
    answers_after_reset: list[int | None] = []

    class ForkOnWait(threading.Event):
        """On the first wait only, call the after-fork reset and call the same source again."""

        def wait(self, timeout: float | None = None) -> bool:
            if calls_again:
                _adapters._reset_after_fork()
                answers_after_reset.append(calls_again.pop().current_major())
            return super().wait(timeout)

    real_fetch = _adapters._Fetch
    monkeypatch.setattr(_adapters, "_Fetch", lambda cache_file: real_fetch(cache_file, done=ForkOnWait()))
    outer = source.current_major()

    assert answers_after_reset == [158], (
        f"after the reset, the forking thread did not start a new fetch and get 158 from the API: {answers_after_reset}"
    )
    assert outer == 158, f"the outer call did not wait for its own fetch and get 158 from the API: {outer}"


@pytest.mark.usefixtures("unhurried")
def test_call_again_inside_lock_after_fork_reset_does_not_break_outer_call(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-099: After a forked child returns to its call, a reentrant call in the locked section keeps the outer call's lock held.

    The after-fork reset recreates the reentry mark, so when a signal handler calls the same source inside the returned outer
    call, that call runs like a first call. If that call, as it ends, also released the lock the outer call holds, the outer call
    would raise `RuntimeError` on leaving the locked section.
    Without a real fork, the test calls the reset function while the outer call waits for the fetch, then calls again inside the
    locked section that marks the fetch overdue.
    """
    fake_api.gate.clear()
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    source = _adapters.LiveMajorSource(None, ONE_DAY)
    armed: list[bool] = []
    held_when_called: list[bool] = []
    reacquired_by_caller: list[bool] = []
    answers_again: list[int | None] = []
    real_now = _adapters._now

    def lock_taken_by_caller() -> bool:
        """Try to take the lock from another thread without waiting. If it cannot be taken, someone holds it now."""
        taken: list[bool] = []

        def try_take() -> None:
            took = source._lock.acquire(blocking=False)
            if took:
                source._lock.release()
            taken.append(took)

        prober = threading.Thread(target=try_take, daemon=True)
        prober.start()
        prober.join(5.0)
        return taken == [False]

    def now_calling_again() -> datetime.datetime:
        if armed and threading.current_thread() is caller:
            armed.pop()
            held_when_called.append(lock_taken_by_caller())
            # Under a regression where a thread cannot take its own lock again, calling again would hang forever, and the thread
            # would stay holding the lock and block later tests too. Try taking it first with a time limit. If that fails, skip
            # the call so the outer call releases the lock and ends.
            reacquired = source._lock.acquire(timeout=1.0)
            reacquired_by_caller.append(reacquired)
            if reacquired:
                source._lock.release()
                answers_again.append(source.current_major())
        return real_now()

    outer_answers: list[int | None] = []
    outer_errors: list[Exception] = []

    def call_outer() -> None:
        try:
            outer_answers.append(source.current_major())
        except Exception as error:
            outer_errors.append(error)

    # A regression where a thread waits for its own lock would hang, so the outer call runs on another thread with a time limit.
    caller = threading.Thread(target=call_outer, daemon=True)

    class ForkOnFirstWait(threading.Event):
        """On the first wait only, call the after-fork reset, and call again when the outer call next asks for the time."""

        first = True

        def wait(self, timeout: float | None = None) -> bool:
            if ForkOnFirstWait.first:
                ForkOnFirstWait.first = False
                _adapters._reset_after_fork()
                armed.append(True)
            return super().wait(timeout)

    monkeypatch.setattr(_adapters, "_now", now_calling_again)
    real_fetch = _adapters._Fetch
    monkeypatch.setattr(_adapters, "_Fetch", lambda cache_file: real_fetch(cache_file, done=ForkOnFirstWait()))
    caller.start()
    caller.join(5.0)

    assert not caller.is_alive(), "the outer call did not return within 5 seconds"
    assert not outer_errors, f"an exception escaped from the outer call: {outer_errors}"
    assert held_when_called == [True], f"the repeated call did not run while the outer call held the lock: {held_when_called}"
    assert reacquired_by_caller == [True], (
        f"the thread of the outer call could not take its own lock again: {reacquired_by_caller}"
    )
    assert answers_again == [None], (
        f"the reentrant call in the locked section did not give the schedule estimate `None`: {answers_again}"
    )
    assert outer_answers == [None], f"a fetch blocked at the gate gave an answer with a deadline of 0: {outer_answers}"


@pytest.mark.usefixtures("unhurried")
def test_overdue_fetch_keeps_live_failure_suppression_of_another_source(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-095: An overdue fetch keeps a backoff that a failure of another source on the same cache file started during the wait.

    Overwriting it would record that failure backoff as the overdue
    fetch's own, and the after-fork reset would clear it in the child.
    The test replaces the wait on the done event to build the state where a
    failure of another source starts a backoff right after the wait times out.
    """
    clock = [NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    fake_api.responses = [page(158, "")]
    fake_api.gate.clear()
    cache_file = tmp_path / _adapters._CACHE_FILE_NAME
    failure_retry_at = NOW + datetime.timedelta(minutes=5)

    class FailureWhileWaiting(threading.Event):
        """After the wait ends, record a backoff as if the fetch of another source had failed."""

        def wait(self, timeout: float | None = None) -> bool:
            finished = super().wait(timeout)
            _adapters._RETRY_AT[cache_file] = failure_retry_at
            return finished

    real_fetch = _adapters._Fetch
    monkeypatch.setattr(_adapters, "_Fetch", lambda cache_file: real_fetch(cache_file, done=FailureWhileWaiting()))
    answer = _adapters.LiveMajorSource(tmp_path, ONE_DAY).current_major()
    retry_at = _adapters._RETRY_AT.get(cache_file)
    # Once that failure backoff ends, only the record of overdue fetches keeps a new fetch from starting beside this one.
    recorded = bool(_adapters._OVERDUE_RUNNING.get(cache_file))
    _adapters._reset_after_fork()

    assert answer is None, f"a fetch blocked at the gate gave an answer with a deadline of 0: {answer}"
    assert retry_at == failure_retry_at, f"the overdue fetch overwrote the live failure backoff of another source: {retry_at}"
    assert recorded, "the overdue fetch was not recorded because the failure backoff of another source was live"
    assert _adapters._RETRY_AT.get(cache_file) == failure_retry_at, (
        f"the after-fork reset cleared the failure backoff of another source: {_adapters._RETRY_AT.get(cache_file)}"
    )


@pytest.mark.usefixtures("unhurried")
def test_r125_source_does_not_fetch_in_the_moment_an_overdue_fetch_fails(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-125: A source does not start a fetch in the moment an overdue fetch on the same cache file fails and leaves the record.

    A source that read the backoff before the failing fetch wrote it, and looked at the record after the fetch left it, saw
    neither and fetched again right after the failure. The test lets the overdue fetch fail and end while the second source
    reads the backoff, once the backoff of the overdue fetch has ended.
    """
    clock = [NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    fake_api.responses = [CannedResponse(b'{"error": {"code": 500, "status": "INTERNAL"}}', status=500)]
    fake_api.gate.clear()
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    first = _adapters.LiveMajorSource(tmp_path, ONE_DAY)
    first.current_major()
    overdue = first._fetch
    reached = fake_api.wait_for_requests(1)
    clock[0] = NOW + datetime.timedelta(minutes=11)
    ended: list[bool] = []

    class FailOnRead(dict[pathlib.Path | None, datetime.datetime]):
        """On the first read, take the value, then let the overdue fetch fail and end before handing the value back."""

        def get(self, key: Any, default: Any = None) -> Any:
            value = super().get(key, default)
            if not ended and overdue is not None and overdue.thread is not None:
                fake_api.gate.set()
                overdue.thread.join(5.0)
                ended.append(not overdue.thread.is_alive())
            return value

    monkeypatch.setattr(_adapters, "_RETRY_AT", FailOnRead(_adapters._RETRY_AT))
    answer = _adapters.LiveMajorSource(tmp_path, ONE_DAY).current_major()
    unfinished = join_fetch_threads()
    left_recorded = _adapters._OVERDUE_RUNNING.get(tmp_path / _adapters._CACHE_FILE_NAME)

    assert reached, "the first fetch did not reach the fake API, so no overdue fetch was set up"
    assert not unfinished, f"fetch threads did not end: {unfinished}"
    assert not left_recorded, f"the overdue fetch stayed in the record after it failed: {left_recorded}"
    assert ended == [True], f"the overdue fetch did not fail and end while the second source read the backoff: {ended}"
    assert answer is None, f"the second source did not return the estimate right after the failure: {answer}"
    assert len(fake_api.requests) == 1, f"the second source fetched right after the failure: {len(fake_api.requests)} requests"


class IterationFails(set[Any]):
    """A set whose iteration raises, as iterating a set does on a build without the GIL while another thread changes it."""

    def __iter__(self) -> Any:
        raise RuntimeError("Set changed size during iteration")


@pytest.mark.usefixtures("unhurried")
def test_r118_source_copies_overdue_record_without_iterating_shared_set(
    fake_api: FakeVersionHistoryApi, tmp_path: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R-118, R-130: Deciding whether to start a fetch copies the shared record of overdue fetches with the set's own method.

    Iterating the shared set raised `RuntimeError` on a build without the GIL when another instance changed it, and the caller
    took that for a thread that cannot start. The test plants a record whose iteration always raises.
    """
    _adapters._OVERDUE_RUNNING[tmp_path / _adapters._CACHE_FILE_NAME] = IterationFails()
    caplog.set_level(logging.DEBUG, logger="macwinua")

    major = _adapters.LiveMajorSource(tmp_path, ONE_DAY).current_major()

    assert major == 158, f"the source did not fetch the API's 158 past a record that cannot be iterated: {major}"
    blamed = [message for message in caplog.messages if "Could not start the fetch thread" in message]
    assert not blamed, f"the source blamed thread start for a record it iterated: {blamed}"


@pytest.mark.usefixtures("unhurried")
def test_call_again_while_waiting_for_fetch_returns_at_once(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-088, R-095: A reentrant call made while the outer call waits for the fetch outside the lock returns at once.

    This is the case of a signal that arrives while the outer call waits
    for the fetch to finish, with a handler that calls the same source.
    The test replaces the wait on the done event and calls again on the same
    thread when the outer call starts waiting and after the fetch ends.
    At first the gate is closed and the fetch cannot finish, so a reentrant call that waited would waste the 2-second deadline.
    The remembered major has outlived its TTL by then, so the answer must be
    `None`. After the fetch ends, the call gives the newly remembered major.
    """
    fake_api.responses = [page(157, ""), page(158, "")]
    clock = [NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 2.0)
    source = _adapters.LiveMajorSource(None, ONE_DAY)
    calls_again: list[_adapters.LiveMajorSource] = []
    answers_again: list[int | None] = []
    waits: list[float | None] = []

    class CallAgainOnWait(threading.Event):
        """If a source is queued, call it again before waiting and open the gate, then call it once more after the fetch ends."""

        def wait(self, timeout: float | None = None) -> bool:
            waits.append(timeout)
            if not calls_again:
                return super().wait(timeout)
            again = calls_again.pop()
            answers_again.append(again.current_major())
            fake_api.gate.set()
            finished = super().wait(timeout)
            answers_again.append(again.current_major())
            return finished

    real_fetch = _adapters._Fetch
    monkeypatch.setattr(_adapters, "_Fetch", lambda cache_file: real_fetch(cache_file, done=CallAgainOnWait()))
    remembered = source.current_major()
    clock[0] = NOW + datetime.timedelta(days=2)
    fake_api.gate.clear()
    calls_again.append(source)
    waits.clear()
    outer = source.current_major()

    assert remembered == 157, f"the first call did not remember 157 from the API: {remembered}"
    assert answers_again == [None, 158], (
        f"the reentrant call did not give `None` for the expired memo, then the new memo 158 after the fetch: {answers_again}"
    )
    assert len(waits) == 1, (
        f"the reentrant call waited until the deadline for a fetch that does not end: {len(waits)} waits {waits}"
    )
    assert outer == 158, f"the outer call did not wait for the fetch and get 158 from the API: {outer}"
    assert len(fake_api.requests) == 2, f"requests other than the two fetches reached the API: {len(fake_api.requests)} requests"


class InterruptedRightAfterTaking:
    """Lock wrapper that raises `KeyboardInterrupt` after the first acquire, before the `with` block, so `__exit__` is not called.

    It produces the same aftermath as a signal handler raising right
    after `with` acquires the lock in Python 3.14 (CPython gh-148874).
    """

    def __init__(self, lock: Any) -> None:
        self._lock = lock
        self._armed = True

    def __enter__(self) -> Any:
        taken = self._lock.__enter__()
        if self._armed:
            self._armed = False
            raise KeyboardInterrupt
        return taken

    def __exit__(self, *exc_info: Any) -> None:
        self._lock.__exit__(*exc_info)

    def release(self) -> None:
        self._lock.release()


@pytest.mark.usefixtures("unhurried")
def test_interrupt_right_after_taking_lock_does_not_leave_lock_held(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-090: An exception between acquiring the lock and entering the `with` block does not leave the lock held by the caller.

    A held lock would make calls from other threads and the fetch thread wait for it forever. A test cannot hit that gap in the
    interpreter, so a wrapper that raises after acquiring the lock produces the same aftermath. Then the test checks that a call
    from another thread starts a fetch and gets an answer.
    """
    fake_api.responses = [page(158, "")]
    source = _adapters.LiveMajorSource(None, ONE_DAY)
    monkeypatch.setattr(source, "_lock", InterruptedRightAfterTaking(source._lock))
    with pytest.raises(KeyboardInterrupt):
        source.current_major()
    answers: list[int | None] = []
    other = threading.Thread(target=lambda: answers.append(source.current_major()), daemon=True)
    other.start()
    other.join(5.0)

    assert answers == [158], (
        f"after the exception the lock stayed held: a call from another thread did not return or get 158 from the API: {answers}"
    )


@pytest.mark.usefixtures("unhurried")
def test_releasing_left_lock_does_not_free_lock_held_by_another_thread(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Releasing the leftover lock after an exception does not free a lock of another thread (the R-090 fix relies on `RLock`).

    While the outer call waits for the fetch, the test holds a call from another
    thread inside the locked section and raises `KeyboardInterrupt` from that wait.
    If the exception handling of the outer call released that lock, the held call would raise `RuntimeError` when it leaves the
    locked section and releases the already released lock.
    """
    fake_api.responses = [page(158, "")]
    source = _adapters.LiveMajorSource(None, ONE_DAY)
    real_now = _adapters._now
    inside, let_go = threading.Event(), threading.Event()

    def now_held_inside_lock() -> datetime.datetime:
        if threading.current_thread() is holder:
            inside.set()
            let_go.wait(5.0)
        return real_now()

    holder_errors: list[RuntimeError] = []

    def hold() -> None:
        try:
            source.current_major()
        except RuntimeError as error:
            holder_errors.append(error)

    holder = threading.Thread(target=hold, daemon=True)

    class InterruptWhileHeld(threading.Event):
        """Hold a call from another thread inside the locked section, then raise `KeyboardInterrupt` in the waiting call."""

        def wait(self, timeout: float | None = None) -> bool:
            if threading.current_thread() is holder:
                return super().wait(timeout)
            holder.start()
            inside.wait(5.0)
            raise KeyboardInterrupt

    monkeypatch.setattr(_adapters, "_now", now_held_inside_lock)
    real_fetch = _adapters._Fetch
    monkeypatch.setattr(_adapters, "_Fetch", lambda cache_file: real_fetch(cache_file, done=InterruptWhileHeld()))
    try:
        with pytest.raises(KeyboardInterrupt):
            source.current_major()
        held = inside.is_set()
    finally:
        let_go.set()
        holder.join(5.0)

    assert held, "the call from another thread did not enter the locked section"
    assert not holder.is_alive(), "the held call from another thread did not return"
    assert not holder_errors, (
        f"the cleanup of the outer call released the lock of another thread, which then failed: {holder_errors}"
    )


@pytest.mark.live
def test_live_dominant_major_matches_offline_estimate_within_one() -> None:
    """The major from the rollout fractions of the real API and the schedule estimate for today differ by at most 1."""
    today = _generator._today()

    live = _chrome.dominant_major(_adapters.fetch_serving_releases())
    estimate = _generator._SCHEDULE.current_major(today)

    assert live is not None, "could not decide the dominant major from the real API response"
    assert abs(live - estimate) <= 1, (
        f"on {today} the real dominant major {live} and the estimate {estimate} differ by more than 1"
    )


@pytest.mark.live
def test_live_serving_releases_shape() -> None:
    """The real API response has the shape the dominant major rule assumes. The chosen fraction group has no pinnable release."""
    releases = _adapters.fetch_serving_releases()

    regular = [release for release in releases if not release.pinnable]
    assert regular, f"no serving release that is not pinnable: {releases}"
    chosen_group = max(release.fraction_group for release in regular)
    pinned_in_group = [release for release in releases if release.fraction_group == chosen_group and release.pinnable]
    assert not pinned_in_group, f"the chosen group {chosen_group} contains pinnable releases: {pinned_in_group}"
    out_of_range = [release for release in releases if not 0 <= release.fraction <= 1]
    assert not out_of_range, f"some releases have a fraction outside 0 to 1: {out_of_range}"
