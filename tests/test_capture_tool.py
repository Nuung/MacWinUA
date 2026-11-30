"""Check the Chrome header capture tool.

It covers the recording server, the record format, the launch arguments, and the temporary profile cleanup.
"""

import http.client
import json
import pathlib
import shutil

import pytest

from tests._support import ROOT
from tools import capture_chrome_headers as capture_tool

# The order and case are mixed on purpose. The server must record them as received.
SENT_HEADERS = [
    ("Host", "127.0.0.1:1"),
    ("Connection", "keep-alive"),
    ("sec-ch-ua", '"Chromium";v="1", "Not A Brand";v="8"'),
    ("Upgrade-Insecure-Requests", "1"),
    ("User-Agent", "capture-test/1"),
    ("Accept", "text/html,*/*;q=0.8"),
    ("Sec-Fetch-Site", "none"),
    ("accept-language", "en-US,en;q=0.9"),
]


def send_request(port: int, path: str, headers: list[tuple[str, str]]) -> None:
    """Send a request with low-level http.client calls that rename nothing and add no headers."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
        for name, value in headers:
            connection.putheader(name, value)
        connection.endheaders()
        connection.getresponse().read()
    finally:
        connection.close()


def test_capture_records_request_line_headers_and_metadata_in_order() -> None:
    """The recording server records the request line and headers of the first `GET /` in received order, and the record puts the
    metadata first."""
    with capture_tool.RecordingServer() as server:
        send_request(server.port, "/favicon.ico", SENT_HEADERS)
        send_request(server.port, "/", SENT_HEADERS)
        request = server.wait(timeout=5)

    assert request is not None, "the recording server did not record a `GET /` request"
    record = capture_tool.build_record(
        request,
        chrome_version="158.0.8127.89",
        mode="headed",
        arguments=["chrome", "--new-window"],
        captured_at="2026-11-29T00:00:00+00:00",
    )
    assert list(record.items()) == [
        ("chrome_version", "158.0.8127.89"),
        ("mode", "headed"),
        ("captured_at", "2026-11-29T00:00:00+00:00"),
        ("arguments", ["chrome", "--new-window"]),
        ("request_line", "GET / HTTP/1.1"),
        ("headers", [[name, value] for name, value in SENT_HEADERS]),
    ], f"the record key order or values differ from what was sent: {record}"


def test_recording_server_keeps_repeated_header_names_in_order() -> None:
    """When a header name arrives twice, keep both in received order, without merging or dropping either."""
    repeated = [("X-Repeated", "first"), ("Accept", "*/*"), ("X-Repeated", "second")]
    with capture_tool.RecordingServer() as server:
        send_request(server.port, "/", repeated)
        request = server.wait(timeout=5)

    assert request is not None, "the recording server did not record a `GET /` request"
    assert request.headers == repeated, f"headers with the same name were not kept as sent: {request.headers}"


def test_recording_server_keeps_only_first_root_request() -> None:
    """When `GET /` arrives twice, keep only the first request and drop the later one."""
    with capture_tool.RecordingServer() as server:
        send_request(server.port, "/", [("X-Order", "first")])
        send_request(server.port, "/", [("X-Order", "second")])
        request = server.wait(timeout=5)

    assert request is not None, "the recording server did not record a `GET /` request"
    assert request.headers == [("X-Order", "first")], f"a request other than the first was kept: {request.headers}"


@pytest.mark.parametrize("mode", ["headless", "headed"])
def test_chrome_arguments_isolate_profile_and_set_mode(mode: capture_tool.Mode) -> None:
    """The launch arguments use the given profile path and language, and the headless switch is present only in headless mode."""
    arguments = capture_tool.chrome_arguments(mode, "/tmp/profile-under-test", "http://127.0.0.1:1/")

    profile_arguments = [argument for argument in arguments if argument.startswith("--user-data-dir")]
    assert profile_arguments == ["--user-data-dir=/tmp/profile-under-test"], (
        f"the profile argument is not exactly the given path: {arguments}"
    )
    assert "--accept-lang=en-US,en" in arguments, f"the language switch is missing: {arguments}"
    assert ("--headless" in arguments) == (mode == "headless"), f"the headless switch does not match {mode} mode: {arguments}"


def test_committed_records_keep_placeholder_instead_of_profile_path() -> None:
    """The arguments of the committed capture records hold the placeholder, not a real temporary profile path."""
    paths = sorted((ROOT / "tests" / "data").glob("chrome-*.json"))
    assert paths, "there are no Chrome capture records in tests/data"

    violations: list[str] = []
    for path in paths:
        arguments = json.loads(path.read_text(encoding="utf-8"))["arguments"]
        profile_arguments = [argument for argument in arguments if argument.startswith("--user-data-dir")]
        if profile_arguments != [f"--user-data-dir={capture_tool.PROFILE_PLACEHOLDER}"]:
            violations.append(f"{path.name}: {profile_arguments}")

    assert not violations, "the profile argument of a capture record is not the placeholder:\n" + "\n".join(violations)


def test_remove_profile_retries_until_directory_is_gone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Even if the first removal fails, it removes again so no temporary profile is left, and it reports nothing once removed."""
    profile_dir = tmp_path / "profile"
    (profile_dir / "Default").mkdir(parents=True)
    (profile_dir / "Default" / "Preferences").write_text("{}", encoding="utf-8")
    real_rmtree = shutil.rmtree
    attempts: list[pathlib.Path] = []

    def fail_first_rmtree(path: pathlib.Path, ignore_errors: bool = False) -> None:
        # A Chrome child process is still writing files into the profile, so the first removal fails.
        attempts.append(path)
        if len(attempts) > 1:
            real_rmtree(path, ignore_errors=ignore_errors)

    monkeypatch.setattr(shutil, "rmtree", fail_first_rmtree)
    monkeypatch.setattr(capture_tool, "PROFILE_REMOVAL_INTERVAL_SECONDS", 0.0)

    capture_tool.remove_profile(profile_dir)

    assert not profile_dir.exists(), f"did not remove again, so the temporary profile is left: {len(attempts)} removals"
    assert attempts == [profile_dir, profile_dir], f"did not remove exactly twice: {attempts}"
    assert capsys.readouterr().err == "", "reported on stderr even though the profile was removed"


def test_remove_profile_reports_leftover_path_on_stderr(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """If removal never succeeds, try only the set number of times and report the leftover path on stderr."""
    profile_dir = tmp_path / "profile"
    profile_dir.mkdir()
    attempts: list[pathlib.Path] = []

    def failing_rmtree(path: pathlib.Path, ignore_errors: bool = False) -> None:
        attempts.append(path)

    monkeypatch.setattr(shutil, "rmtree", failing_rmtree)
    monkeypatch.setattr(capture_tool, "PROFILE_REMOVAL_ATTEMPTS", 3)
    monkeypatch.setattr(capture_tool, "PROFILE_REMOVAL_INTERVAL_SECONDS", 0.0)

    capture_tool.remove_profile(profile_dir)

    assert attempts == [profile_dir] * 3, f"did not remove the set number of times: {attempts}"
    error = capsys.readouterr().err
    assert str(profile_dir) in error, f"did not report the leftover profile path on stderr: {error!r}"
