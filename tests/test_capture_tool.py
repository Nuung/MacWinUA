"""Chrome 헤더 캡처 도구의 기록 서버, 기록 형식, 실행 인자, 임시 프로필 정리를 확인한다."""

import http.client
import json
import pathlib
import shutil

import pytest

from tests.conftest import ROOT
from tools import capture_chrome_headers as capture_tool

# 순서와 대소문자를 일부러 섞었다. 서버는 받은 그대로 적어야 한다.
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
    """이름을 바꾸거나 헤더를 더하지 않는 http.client 저수준 호출로 요청을 보낸다."""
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
    """기록 서버는 첫 `GET /`의 요청 줄과 헤더를 받은 순서대로 적고, 기록은 메타데이터를 앞에 둔다."""
    with capture_tool.RecordingServer() as server:
        send_request(server.port, "/favicon.ico", SENT_HEADERS)
        send_request(server.port, "/", SENT_HEADERS)
        request = server.wait(timeout=5)

    assert request is not None, "기록 서버가 `GET /` 요청을 받아 적지 못함"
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
    ], f"기록의 키 순서나 값이 보낸 것과 다름: {record}"


def test_recording_server_keeps_repeated_header_names_in_order() -> None:
    """이름이 같은 헤더가 두 번 오면 합치거나 버리지 않고 받은 순서대로 둘 다 남긴다."""
    repeated = [("X-Repeated", "first"), ("Accept", "*/*"), ("X-Repeated", "second")]
    with capture_tool.RecordingServer() as server:
        send_request(server.port, "/", repeated)
        request = server.wait(timeout=5)

    assert request is not None, "기록 서버가 `GET /` 요청을 받아 적지 못함"
    assert request.headers == repeated, f"이름이 같은 헤더가 보낸 대로 남지 않음: {request.headers}"


def test_recording_server_keeps_only_first_root_request() -> None:
    """`GET /`가 두 번 오면 첫 요청만 남기고 뒤 요청은 버린다."""
    with capture_tool.RecordingServer() as server:
        send_request(server.port, "/", [("X-Order", "first")])
        send_request(server.port, "/", [("X-Order", "second")])
        request = server.wait(timeout=5)

    assert request is not None, "기록 서버가 `GET /` 요청을 받아 적지 못함"
    assert request.headers == [("X-Order", "first")], f"첫 요청이 아닌 것이 남음: {request.headers}"


@pytest.mark.parametrize("mode", ["headless", "headed"])
def test_chrome_arguments_isolate_profile_and_set_mode(mode: capture_tool.Mode) -> None:
    """실행 인자는 받은 프로필 경로와 언어를 쓰고, headless 스위치는 headless 모드에만 넣는다."""
    arguments = capture_tool.chrome_arguments(mode, "/tmp/profile-under-test", "http://127.0.0.1:1/")

    profile_arguments = [argument for argument in arguments if argument.startswith("--user-data-dir")]
    assert profile_arguments == ["--user-data-dir=/tmp/profile-under-test"], f"프로필 인자가 받은 경로 하나가 아님: {arguments}"
    assert "--accept-lang=en-US,en" in arguments, f"언어를 맞추는 스위치가 없음: {arguments}"
    assert ("--headless" in arguments) == (mode == "headless"), f"{mode} 모드와 headless 스위치가 맞지 않음: {arguments}"


def test_committed_records_keep_placeholder_instead_of_profile_path() -> None:
    """저장소에 둔 캡처 기록의 인자에는 실제 임시 프로필 경로 대신 자리표시가 남아 있다."""
    paths = sorted((ROOT / "tests" / "data").glob("chrome-*.json"))
    assert paths, "tests/data에 Chrome 캡처 기록이 없음"

    violations: list[str] = []
    for path in paths:
        arguments = json.loads(path.read_text(encoding="utf-8"))["arguments"]
        profile_arguments = [argument for argument in arguments if argument.startswith("--user-data-dir")]
        if profile_arguments != [f"--user-data-dir={capture_tool.PROFILE_PLACEHOLDER}"]:
            violations.append(f"{path.name}: {profile_arguments}")

    assert not violations, "캡처 기록의 프로필 인자가 자리표시가 아님:\n" + "\n".join(violations)


def test_remove_profile_retries_until_directory_is_gone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """첫 지우기가 실패해도 다시 지워 임시 프로필이 남지 않고, 지웠으면 아무것도 알리지 않는다."""
    profile_dir = tmp_path / "profile"
    (profile_dir / "Default").mkdir(parents=True)
    (profile_dir / "Default" / "Preferences").write_text("{}", encoding="utf-8")
    real_rmtree = shutil.rmtree
    attempts: list[pathlib.Path] = []

    def fail_first_rmtree(path: pathlib.Path, ignore_errors: bool = False) -> None:
        # Chrome의 하위 프로세스가 프로필에 파일을 쓰는 중이라 첫 지우기가 실패한 상황이다.
        attempts.append(path)
        if len(attempts) > 1:
            real_rmtree(path, ignore_errors=ignore_errors)

    monkeypatch.setattr(shutil, "rmtree", fail_first_rmtree)
    monkeypatch.setattr(capture_tool, "PROFILE_REMOVAL_INTERVAL_SECONDS", 0.0)

    capture_tool.remove_profile(profile_dir)

    assert not profile_dir.exists(), f"다시 지우지 않아 임시 프로필이 남음: 지우기 {len(attempts)}번"
    assert attempts == [profile_dir, profile_dir], f"지우기를 두 번 하지 않음: {attempts}"
    assert capsys.readouterr().err == "", "지웠는데도 stderr에 알림이 나감"


def test_remove_profile_reports_leftover_path_on_stderr(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """끝내 지우지 못하면 정한 횟수만 시도하고 남은 경로를 stderr에 알린다."""
    profile_dir = tmp_path / "profile"
    profile_dir.mkdir()
    attempts: list[pathlib.Path] = []

    def failing_rmtree(path: pathlib.Path, ignore_errors: bool = False) -> None:
        attempts.append(path)

    monkeypatch.setattr(shutil, "rmtree", failing_rmtree)
    monkeypatch.setattr(capture_tool, "PROFILE_REMOVAL_ATTEMPTS", 3)
    monkeypatch.setattr(capture_tool, "PROFILE_REMOVAL_INTERVAL_SECONDS", 0.0)

    capture_tool.remove_profile(profile_dir)

    assert attempts == [profile_dir] * 3, f"지우기를 정한 횟수만큼 하지 않음: {attempts}"
    error = capsys.readouterr().err
    assert str(profile_dir) in error, f"남은 프로필 경로를 stderr에 알리지 않음: {error!r}"
