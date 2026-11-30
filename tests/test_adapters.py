"""패키지 밖과 닿는 부분(API 조회, 로그 설정)을 확인한다. `live` 표식 시험만 실제 API를 부른다."""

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
import urllib.error
import urllib.request
from typing import Any

import pytest

from macwinua import _adapters, _chrome, _generator
from tests._support import HANGUL, RELEASES_PATH, ROOT, CannedResponse, FakeVersionHistoryApi

FIRST_PAGE_TARGET = f"{RELEASES_PATH}?filter=endtime=none&pageSize=100"
# 캐시의 받은 시각과 견줄 「지금」으로 고정하는 순간이다.
NOW = datetime.datetime(2026, 11, 20, 12, 0, tzinfo=datetime.UTC)
ONE_DAY = datetime.timedelta(hours=24)
# 새 프로세스에서 fork 뒤 함수 등록을 가로챈 채 바깥 층을 import하고, 재설정 함수가 자식 쪽에 등록됐는지 찍는다.
# 표준 라이브러리 모듈도 import될 때 자기 함수를 등록하므로, 받은 등록 가운데 재설정 함수를 담은 것이 있는지만 본다.
FORK_HOOK_PROBE = """
import os

registered = []
os.register_at_fork = lambda **hooks: registered.append(hooks)
import macwinua._adapters as adapters

print(any(hooks == {"after_in_child": adapters._reset_after_fork} for hooks in registered))
"""


def page(major: int, next_cursor: str) -> CannedResponse:
    """release 하나와 다음 쪽 표가 든 API 응답 한 쪽을 만든다. 표가 빈 문자열이면 마지막 쪽이다."""
    release = {"version": f"{major}.0.1.1", "fraction": 0.1, "fractionGroup": "1", "pinnable": False}
    return CannedResponse(json.dumps({"releases": [release], "nextPageToken": next_cursor}).encode())


def test_package_logger_has_null_handler() -> None:
    """패키지 로거에는 아무것도 하지 않는 처리기가 달려 있다. 로깅을 설정하지 않은 사용자의 stderr로 로그가 새지 않는다."""
    handlers = logging.getLogger("macwinua").handlers

    assert any(isinstance(handler, logging.NullHandler) for handler in handlers), f"NullHandler가 없음: {handlers}"


def test_r016_package_version_falls_back_when_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-016: 설치 정보가 없는 소스 트리에서는 버전을 읽을 수 없다. 그때도 예외 없이 `0+unknown`을 돌려준다.

    공개 입구가 import될 때 이 함수를 부르므로, 여기서 예외가 나면 패키지 import가 실패한다.
    """

    def not_installed(distribution_name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(distribution_name)

    monkeypatch.setattr(importlib.metadata, "version", not_installed)

    version = _adapters.package_version()

    assert version == "0+unknown", f"설치 정보가 없을 때의 대체 버전이 아님: {version!r}"


@pytest.mark.parametrize(
    ("pages", "targets", "majors"),
    [
        # 표의 `+`, `/`, `=`는 질의 문자열에서 뜻이 있는 글자라 퍼센트로 바꿔 보낸다.
        pytest.param(
            [page(150, "a+b/c=="), page(151, "")],
            [FIRST_PAGE_TARGET, f"{FIRST_PAGE_TARGET}&pageToken=a%2Bb%2Fc%3D%3D"],
            [150, 151],
            id="two-pages",
        ),
        # 일곱 쪽 모두 다음 쪽이 있다고 답해도 다섯 쪽까지만 묻는다.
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
    """응답에 다음 쪽 표가 있으면 그 표를 붙여 다음 쪽을 묻고 모든 쪽의 release를 모은다. 표가 끝없이 와도 다섯 쪽에서 멈춘다."""
    fake_api.responses = pages

    releases = _adapters.fetch_serving_releases()

    requested = [request.target for request in fake_api.requests]
    assert requested == targets, f"쪽마다 보낸 요청의 경로와 질의가 다름: {requested}"
    collected = [release.major for release in releases]
    assert collected == majors, f"물은 쪽의 release를 차례로 모으지 않음: {collected}"


def test_accepts_response_body_of_exactly_one_mebibyte(fake_api: FakeVersionHistoryApi) -> None:
    """응답 본문의 크기가 상한인 1 MiB와 꼭 같으면 받는다. 한 바이트라도 넘어야 실패로 본다."""
    body = page(158, "").body
    fake_api.responses = [CannedResponse(body + b" " * (1024 * 1024 - len(body)))]

    releases = _adapters.fetch_serving_releases()

    assert len(fake_api.responses[0].body) == 1024 * 1024, f"시험 본문이 1 MiB가 아님: {len(fake_api.responses[0].body)}바이트"
    collected = [release.major for release in releases]
    assert collected == [158], f"꼭 1 MiB인 본문의 release를 읽지 않음: {collected}"


def test_r037_fetch_closes_http_error_response_before_raising(fake_api: FakeVersionHistoryApi) -> None:
    """R-037: API가 HTTP 오류로 답하면 그 오류 응답을 닫은 뒤 오류를 올린다."""
    fake_api.responses = [CannedResponse(b"{}", status=500)]

    with pytest.raises(urllib.error.HTTPError) as caught:
        _adapters.fetch_serving_releases()

    assert caught.value.closed, "HTTP 500 오류 응답을 닫지 않고 올림"


def test_api_request_socket_timeout_is_two_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    """API 요청의 연결과 읽기는 각각 2초를 넘기면 그만둔다. 다른 시험은 이 값을 바꿔 끼우고 돌아서 여기서 따로 본다.

    요청을 실제로 보내지 않게, 요청을 여는 자리를 가짜로 바꿔 받은 시간 제한만 적고 연결 실패를 낸다.
    """
    received: list[object] = []

    def refuse_and_record(self: urllib.request.OpenerDirector, fullurl: Any, data: Any = None, timeout: Any = None) -> Any:
        received.append(timeout)
        raise OSError("요청을 보내지 않게 해 둠")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse_and_record)

    with pytest.raises(OSError):
        _adapters.fetch_serving_releases()

    assert received == [2.0], f"API 요청의 소켓 시간 제한이 2.0초가 아님: {received}"


def test_adapters_registers_fork_reset_on_import() -> None:
    """바깥 층은 import될 때 fork로 생긴 자식 프로세스에서 돌 재설정 함수를 운영체제에 등록한다.

    등록이 빠지면 조회 중에 fork된 자식이 풀리지 않을 락을 기다린다. 등록은 한 번 하면 되돌릴 수 없어 새 프로세스에서 본다.
    """
    result = subprocess.run(
        [sys.executable, "-B", "-c", FORK_HOOK_PROBE],
        cwd=ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, f"탐침이 실패로 끝남(종료 코드 {result.returncode}):\n{result.stdout}{result.stderr}"
    assert result.stdout.strip() == "True", f"import될 때 fork 뒤 재설정 함수를 등록하지 않음: {result.stdout!r}"


def test_fetch_deadline_is_two_seconds() -> None:
    """메이저를 묻는 호출이 API를 기다려 주는 마감은 2초다. 다른 시험은 이 값을 바꿔 끼우고 돌아서 여기서 따로 본다."""
    assert _adapters._FETCH_DEADLINE_SECONDS == 2.0, f"조회 마감이 2.0초가 아님: {_adapters._FETCH_DEADLINE_SECONDS}"


def test_r009_reads_cache_once(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    """R-009: 메이저를 한 번 정하는 동안 캐시 파일은 한 번만 읽는다. 읽은 값은 기억해 두어 다음 호출에서도 다시 읽지 않는다."""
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

    assert (first, second) == (156, 156), f"한 시간 전에 받은 캐시의 메이저 156을 쓰지 않음: {first}, {second}"
    assert reads_in_first_call == [cache_file], f"첫 호출이 캐시 파일을 한 번 읽지 않음: {reads_in_first_call}"
    assert reads == [cache_file], f"읽은 값을 기억하지 않고 다음 호출에서 캐시 파일을 다시 읽음: {reads}"


def test_reads_cache_file_of_exactly_four_kibibytes(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """캐시 파일의 크기가 상한인 4 KiB와 꼭 같으면 읽어 쓴다. 한 바이트라도 넘어야 무시하고 API에 묻는다.

    한 시간 전에 받은 메이저 156을 적은 내용 뒤에 공백을 붙여 꼭 4096바이트로 맞춘다. 무시하면 가짜 API의 158이 나온다.
    """
    monkeypatch.setattr(_adapters, "_now", lambda: NOW)
    body = b'{"schema": 1, "major": 156, "fetched_at": "2026-11-20T11:00:00+00:00"}'
    content = body + b" " * (4096 - len(body))
    (tmp_path / "chrome-stable-major.json").write_bytes(content)
    source = _adapters.LiveMajorSource(tmp_path, ONE_DAY)

    major = source.current_major()

    assert len(content) == 4096, f"시험 캐시 내용이 4096바이트가 아님: {len(content)}바이트"
    assert major == 156, f"꼭 4 KiB인 캐시의 메이저 156을 쓰지 않음: {major}"
    assert not fake_api.requests, f"꼭 4 KiB인 캐시를 두고 API에 물음: 요청 {len(fake_api.requests)}번"


def test_cache_write_failure_does_not_raise(
    fake_api: FakeVersionHistoryApi, tmp_path: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    """캐시 디렉터리를 만들 수 없어 캐시를 쓰지 못해도 예외를 내지 않고 API에서 받은 메이저를 돌려준다.

    쓰지 못한 까닭은 한국어 DEBUG 로그로만 남긴다.
    """
    blocker = tmp_path / "not-a-directory"
    blocker.write_bytes(b"")
    caplog.set_level(logging.DEBUG, logger="macwinua")
    source = _adapters.LiveMajorSource(blocker / "cache", ONE_DAY)

    major = source.current_major()

    assert major == 158, f"캐시를 쓰지 못했을 때 API의 다수 메이저 158을 돌려주지 않음: {major}"
    assert len(fake_api.requests) == 1, f"API에 한 번 묻지 않음: 요청 {len(fake_api.requests)}번"
    explained = [message for message in caplog.messages if "캐시" in message and HANGUL.search(message)]
    assert explained, f"캐시를 쓰지 못한 까닭을 로그로 남기지 않음: {caplog.messages}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"WARNING 이상의 로그가 있음: {loud}"


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("bad\0dir", id="nul"),
        pytest.param("bad\ud800dir", id="lone-surrogate"),
    ],
)
def test_r061_write_cache_does_not_raise_for_unusable_path(name: str, tmp_path: pathlib.Path) -> None:
    """R-061: 캐시 경로에 NUL이나 외톨이 대리 글자가 있어도 캐시 쓰기는 예외 없이 끝난다.

    이런 경로로 디렉터리를 만들면 `OSError`가 아니라 `ValueError`(`UnicodeEncodeError` 포함)가 난다.
    """
    try:
        _adapters._write_cache(tmp_path / name / "chrome-stable-major.json", _adapters._FetchedMajor(158, NOW))
    except ValueError as error:
        pytest.fail(f"캐시 경로를 쓸 수 없을 때 캐시 쓰기가 예외를 냄: {error!r}")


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
    """오프라인 환경 변수는 `1`, `true`, `yes`, `on`일 때만 켜진 것이고 대소문자와 앞뒤 공백은 가리지 않는다.

    그 밖의 값과 없는 변수는 꺼진 것이다.
    """
    if value is None:
        monkeypatch.delenv("MACWINUA_OFFLINE")
    else:
        monkeypatch.setenv("MACWINUA_OFFLINE", value)

    assert _adapters.offline_from_env() is offline, f"MACWINUA_OFFLINE={value!r}일 때 오프라인 판정이 {offline}가 아님"


@pytest.mark.parametrize(
    ("platform", "environment", "expected"),
    [
        # 변수 값의 `{root}`는 시험의 임시 디렉터리로 바뀐다. 기대값은 그 디렉터리에서 본 경로이고, 홈은 그 아래 `home`이다.
        pytest.param("darwin", {}, "home/Library/Caches/macwinua", id="darwin"),
        pytest.param("win32", {"LOCALAPPDATA": "{root}/local"}, "local/macwinua/Cache", id="win32-with-localappdata"),
        pytest.param("win32", {}, "home/AppData/Local/macwinua/Cache", id="win32-without-localappdata"),
        # XDG 처리와 같게, 절대 경로가 아닌 값은 없는 것으로 본다.
        pytest.param("win32", {"LOCALAPPDATA": "local"}, "home/AppData/Local/macwinua/Cache", id="win32-localappdata-relative"),
        pytest.param("linux", {"XDG_CACHE_HOME": "{root}/xdg"}, "xdg/macwinua", id="linux-xdg-absolute"),
        # XDG 규격은 절대 경로가 아닌 값을 무시하라고 한다.
        pytest.param("linux", {"XDG_CACHE_HOME": "xdg"}, "home/.cache/macwinua", id="linux-xdg-relative"),
        pytest.param("linux", {}, "home/.cache/macwinua", id="linux-without-xdg"),
    ],
)
def test_default_cache_dir_follows_os_convention(
    platform: str, environment: dict[str, str], expected: str, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """기본 캐시 디렉터리는 운영체제마다 사용자 캐시를 두는 관례를 따른다. 경로만 셈하고 디렉터리를 만들지는 않는다."""
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    for name in ("LOCALAPPDATA", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value.format(root=tmp_path))

    cache_dir = _adapters.default_cache_dir(platform)

    assert cache_dir == tmp_path.joinpath(*expected.split("/")), f"{platform}의 기본 캐시 디렉터리가 관례와 다름: {cache_dir}"
    assert not list(tmp_path.iterdir()), f"경로를 셈하면서 파일이나 디렉터리를 만듦: {list(tmp_path.iterdir())}"


@pytest.mark.parametrize("platform", ["darwin", "win32", "linux"])
def test_default_cache_dir_is_unknown_without_home(platform: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """홈 디렉터리를 알아낼 수 없으면 예외를 내지 않고 기본 캐시 디렉터리가 없다고 답한다."""

    def unknown_home(cls: type[pathlib.Path]) -> pathlib.Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(pathlib.Path, "home", classmethod(unknown_home))
    for name in ("LOCALAPPDATA", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)

    cache_dir = _adapters.default_cache_dir(platform)

    assert cache_dir is None, f"홈을 모르는데 기본 캐시 디렉터리를 돌려줌: {cache_dir}"


@pytest.mark.usefixtures("unhurried")
def test_source_skips_file_cache_when_default_cache_dir_is_unknown(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """기본 캐시 디렉터리를 알 수 없으면 파일 캐시 없이 돈다. 예외 없이 API에서 받은 메이저를 돌려준다."""
    monkeypatch.setattr(_adapters, "default_cache_dir", lambda platform: None)
    source = _adapters.LiveMajorSource(None, ONE_DAY)

    major = source.current_major()

    assert major == 158, f"파일 캐시를 쓸 수 없을 때 API의 다수 메이저 158을 돌려주지 않음: {major}"


@pytest.mark.usefixtures("unhurried")
def test_after_fork_hook_resets_fetch_state(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-081: fork 뒤 자식에서 도는 재설정 함수는 살아 있는 출처의 락을 풀린 새 락으로 바꾸고 진행 중이던 조회 표시를 지운다.

    fork는 부른 스레드만 자식으로 옮긴다. 다른 스레드가 락 구간 안에 있던 때의 락과 상태, 진행 중 표시는 그대로 복제되어,
    재설정이 없으면 자식의 호출이 풀리지 않을 락이나 끝나지 않을 조회를 기다린다.
    진행 중이던 조회가 마감을 넘겨 건 억제도 지운다. 자식에는 그 조회가 없어 성공으로 풀리지 않기 때문이다.
    실제로 fork하지 않고, 다른 스레드의 호출을 락 구간 안에 붙잡아 그 상태를 만든 뒤 재설정 함수를 불러,
    그 뒤의 호출이 새 조회를 띄워 답을 얻는지 본다.
    """
    fake_api.responses = [page(158, ""), dataclasses.replace(page(158, ""), ignores_gate=True)]
    fake_api.gate.clear()
    source = _adapters.LiveMajorSource(None, ONE_DAY)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    before_fork = source.current_major()
    fetch_in_progress = fake_api.wait_for_requests(1)
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    # 락 구간 안에서 지금 시각을 묻는 순간에 붙잡아 둔다. fork된 자식에는 그 호출을 끝내 줄 스레드가 없다.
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
        assert inside.wait(5.0), "다른 스레드의 호출이 락 구간 안에 들어가지 않음"
        _adapters._reset_after_fork()
        call.start()
        call.join(5.0)
    finally:
        let_go.set()
        holder.join(5.0)

    assert before_fork is None, f"게이트에 막힌 조회가 마감 0에 답을 냄: {before_fork}"
    assert fetch_in_progress, "첫 조회가 가짜 API에 닿지 않아 진행 중인 상태를 만들지 못함"
    assert answers == [158], f"재설정 뒤의 호출이 새 조회를 띄워 API의 158을 얻지 못함: {answers}"


@pytest.mark.usefixtures("unhurried")
def test_after_fork_hook_keeps_failure_suppression_set_later_by_another_source(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-087: 진행 중이던 조회가 마감을 넘겨 건 억제를 그 뒤 다른 출처의 실패가 새로 걸었으면, fork 뒤 재설정은 그 억제를 남긴다.

    첫 출처의 조회는 게이트에 막혀 마감을 넘기고 억제를 건다. 그 억제가 지난 11분 뒤, 같은 캐시 파일을 쓰는 둘째 출처의 조회가
    실패해 억제를 새로 건다. 그 실패 억제는 자식에서도 살아 있어야 하므로, 재설정은 첫 조회가 건 억제일 때만 지운다.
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
    _adapters.LiveMajorSource(tmp_path, ONE_DAY).current_major()
    failure_retry_at = _adapters._RETRY_AT.get(cache_file)

    _adapters._reset_after_fork()

    assert fetch_waiting, "첫 출처의 조회가 가짜 API에 닿지 않아 마감을 넘긴 조회를 만들지 못함"
    assert failure_retry_at == clock[0] + datetime.timedelta(minutes=10), (
        f"둘째 출처의 조회가 실패했는데 그때부터 10분의 억제를 걸지 않음: {failure_retry_at}"
    )
    assert _adapters._RETRY_AT.get(cache_file) == failure_retry_at, (
        f"fork 뒤 재설정이 다른 출처의 실패 억제를 지움: {_adapters._RETRY_AT.get(cache_file)}"
    )


@pytest.mark.usefixtures("unhurried")
def test_after_fork_hook_resets_reentry_mark_of_forking_thread(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-092: 호출 안에서 fork한 자식에서는, 재설정 뒤 fork를 부른 스레드가 다시 부른 호출도 새 조회를 띄워 답을 얻는다.

    fork를 부른 스레드는 자식의 주 스레드가 되고, 그 스레드가 이 출처의 호출 안에 있다는 표시도 그대로 이어진다.
    시그널 처리기 안에서 fork한 자식이 처리기에서 돌아오지 않으면(워커를 띄우는 서버 따위) 그 표시가 영영 켜져 있어,
    자식의 호출이 모두 다시 들어온 호출로 여겨져 일정 추정만 낸다.
    실제로 fork하지 않고, 바깥 호출이 조회를 기다리는 순간에 재설정 함수를 부른 뒤 같은 스레드에서 다시 부른다.
    """
    fake_api.responses = [page(158, ""), page(158, "")]
    source = _adapters.LiveMajorSource(None, ONE_DAY)
    calls_again = [source]
    answers_after_reset: list[int | None] = []

    class ForkOnWait(threading.Event):
        """처음 기다릴 때만 fork 뒤 재설정을 부르고 같은 출처를 다시 부른다."""

        def wait(self, timeout: float | None = None) -> bool:
            if calls_again:
                _adapters._reset_after_fork()
                answers_after_reset.append(calls_again.pop().current_major())
            return super().wait(timeout)

    real_fetch = _adapters._Fetch
    monkeypatch.setattr(_adapters, "_Fetch", lambda cache_file: real_fetch(cache_file, done=ForkOnWait()))
    outer = source.current_major()

    assert answers_after_reset == [158], (
        f"재설정 뒤 fork를 부른 스레드의 호출이 새 조회를 띄워 API의 158을 얻지 못함: {answers_after_reset}"
    )
    assert outer == 158, f"바깥 호출이 자기 조회를 기다려 API의 158을 얻지 못함: {outer}"


@pytest.mark.usefixtures("unhurried")
def test_call_again_inside_lock_after_fork_reset_does_not_break_outer_call(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-099: 호출 안에서 fork한 자식이 그 호출로 돌아온 뒤, 락 구간 안에서 다시 들어온 호출이 바깥 호출의 락을 풀지 않는다.

    fork 뒤 재설정이 호출 안 표시를 새로 만들어, 돌아온 바깥 호출 안에서 시그널 처리기가 같은 출처를 부르면 그 호출은
    처음 부른 호출처럼 돈다. 그 호출이 끝나며 바깥 호출이 쥔 락까지 풀면, 바깥 호출이 락 구간을 나갈 때 `RuntimeError`가 난다.
    실제로 fork하지 않고, 바깥 호출이 조회를 기다리는 순간에 재설정 함수를 부르고, 마감 넘김을 적는 락 구간 안에서 다시 부른다.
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
        """다른 스레드에서 락을 기다리지 않고 잡아 보아, 잡히지 않으면 지금 누가 쥐고 있다고 본다."""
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
            # 같은 스레드가 쥔 락을 다시 잡을 수 없는 회귀면 다시 부르면 영영 멈추고, 그 스레드가 락을 쥔 채 남아 뒤 시험까지
            # 막는다. 상한을 두고 먼저 잡아 보고, 못 잡으면 다시 부르지 않아 바깥 호출이 락을 놓고 끝나게 한다.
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

    # 같은 스레드가 쥔 락을 다시 기다리는 회귀가 오면 멈추므로, 바깥 호출은 상한을 두고 다른 스레드에서 돌린다.
    caller = threading.Thread(target=call_outer, daemon=True)

    class ForkOnFirstWait(threading.Event):
        """처음 기다릴 때만 fork 뒤 재설정을 부르고, 그 뒤 바깥 호출이 지금 시각을 물을 때 다시 부르게 한다."""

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

    assert not caller.is_alive(), "바깥 호출이 5초 안에 돌아오지 못함"
    assert not outer_errors, f"바깥 호출에서 예외가 새어 나감: {outer_errors}"
    assert held_when_called == [True], f"다시 부른 때가 바깥 호출이 락을 쥔 구간 안이 아님: {held_when_called}"
    assert reacquired_by_caller == [True], f"바깥 호출의 스레드가 자기가 쥔 락을 다시 잡지 못함: {reacquired_by_caller}"
    assert answers_again == [None], f"락 구간 안에서 다시 들어온 호출이 일정 추정 `None`을 내지 않음: {answers_again}"
    assert outer_answers == [None], f"게이트에 막힌 조회가 마감 0에 답을 냄: {outer_answers}"


@pytest.mark.usefixtures("unhurried")
def test_overdue_fetch_keeps_live_failure_suppression_of_another_source(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-095: 마감을 넘긴 조회는, 그 조회를 기다리는 사이에 같은 캐시 파일을 쓰는 다른 출처의 실패가 건 억제를 덮지 않는다.

    덮으면 그 실패 억제가 마감을 넘긴 조회의 것으로 적혀, fork 뒤 재설정이 자식에서 그 억제를 지운다.
    완료 표시의 기다림을 바꿔 끼워, 기다림이 시간 초과로 끝난 바로 뒤에 다른 출처의 실패가 억제를 건 상태를 만든다.
    """
    clock = [NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    fake_api.responses = [page(158, "")]
    fake_api.gate.clear()
    cache_file = tmp_path / _adapters._CACHE_FILE_NAME
    failure_retry_at = NOW + datetime.timedelta(minutes=5)

    class FailureWhileWaiting(threading.Event):
        """기다림이 끝난 뒤, 다른 출처의 조회가 실패해 억제를 건 것처럼 적어 둔다."""

        def wait(self, timeout: float | None = None) -> bool:
            finished = super().wait(timeout)
            _adapters._RETRY_AT[cache_file] = failure_retry_at
            return finished

    real_fetch = _adapters._Fetch
    monkeypatch.setattr(_adapters, "_Fetch", lambda cache_file: real_fetch(cache_file, done=FailureWhileWaiting()))
    answer = _adapters.LiveMajorSource(tmp_path, ONE_DAY).current_major()
    retry_at = _adapters._RETRY_AT.get(cache_file)
    _adapters._reset_after_fork()

    assert answer is None, f"게이트에 막힌 조회가 마감 0에 답을 냄: {answer}"
    assert retry_at == failure_retry_at, f"마감을 넘긴 조회가 다른 출처의 살아 있는 실패 억제를 덮음: {retry_at}"
    assert _adapters._RETRY_AT.get(cache_file) == failure_retry_at, (
        f"fork 뒤 재설정이 다른 출처의 실패 억제를 지움: {_adapters._RETRY_AT.get(cache_file)}"
    )


@pytest.mark.usefixtures("unhurried")
def test_call_again_while_waiting_for_fetch_returns_at_once(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-088, R-095: 락을 놓고 조회를 기다리는 사이에 같은 스레드에서 다시 들어온 호출은 기다리지 않고 바로 돌려준다.

    바깥 호출이 조회가 끝나기를 기다리는 동안 온 시그널의 처리기가 같은 출처를 부르는 경우다.
    완료 표시의 기다림을 바꿔 끼워, 바깥 호출이 기다리기 시작하는 순간과 조회가 끝난 뒤에 같은 스레드에서 다시 부른다.
    처음에는 게이트를 닫아 두어 조회가 끝나지 않으므로, 다시 들어온 호출이 기다리면 마감 2초를 헛되이 넘긴다.
    그때 기억해 둔 메이저는 유효 기간이 지났으므로 `None`이어야 한다. 조회가 끝난 뒤에는 새로 기억한 메이저를 낸다.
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
        """다시 부를 출처가 있으면, 기다리기 전에 다시 부르고 게이트를 열며, 조회가 끝난 뒤에 한 번 더 다시 부른다."""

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

    assert remembered == 157, f"첫 호출이 API의 157을 기억하지 않음: {remembered}"
    assert answers_again == [None, 158], (
        f"다시 들어온 호출이 유효 기간이 지난 기억값 대신 `None`을, 조회가 끝난 뒤에는 새 기억값 158을 내지 않음: {answers_again}"
    )
    assert len(waits) == 1, f"다시 들어온 호출이 끝나지 않는 조회를 마감까지 기다림: 기다림 {len(waits)}번 {waits}"
    assert outer == 158, f"바깥 호출이 조회를 기다려 API의 158을 얻지 못함: {outer}"
    assert len(fake_api.requests) == 2, f"두 조회 말고도 API에 요청이 감: {len(fake_api.requests)}번"


class InterruptedRightAfterTaking:
    """감싼 락을 처음 얻을 때 얻은 뒤에 `KeyboardInterrupt`를 낸다. `with` 구간에 들어가기 전이라 `__exit__`은 불리지 않는다.

    Python 3.14에서 `with`가 락을 얻은 바로 뒤에 시그널 처리기가 예외를 낸 때(CPython gh-148874)와 같은 뒤 상태를 만든다.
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
    """R-090: 락을 얻은 바로 뒤 `with` 구간에 들어가기 전에 예외가 나도, 그 락이 부른 스레드에 쥔 채로 남지 않는다.

    남으면 다른 스레드의 호출과 조회 스레드가 그 락을 끝없이 기다린다. 인터프리터의 그 틈은 시험에서 맞출 수 없어,
    락을 얻은 뒤 예외를 내는 감싸개로 같은 뒤 상태를 만든다. 그 뒤 다른 스레드의 호출이 조회를 띄워 답을 얻는지 본다.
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

    assert answers == [158], f"예외 뒤 락이 남아 다른 스레드의 호출이 돌아오지 못하거나 API의 158을 얻지 못함: {answers}"


@pytest.mark.usefixtures("unhurried")
def test_releasing_left_lock_does_not_free_lock_held_by_another_thread(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """예외로 끝나는 호출이 남은 락을 풀 때, 그때 다른 스레드가 쥔 락은 풀지 않는다(R-090의 고침이 `RLock`에 기대는 부분).

    바깥 호출이 조회를 기다리는 사이에 다른 스레드의 호출을 락 구간 안에 붙잡아 두고, 그 기다림에서 `KeyboardInterrupt`를 낸다.
    바깥 호출의 예외 처리가 그 락을 풀어 버리면, 붙잡혔던 호출이 락 구간을 나갈 때 이미 풀린 락을 다시 풀다 `RuntimeError`를 낸다.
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
        """다른 스레드의 호출을 락 구간 안에 붙잡아 둔 뒤, 기다리던 호출에 `KeyboardInterrupt`를 낸다."""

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

    assert held, "다른 스레드의 호출이 락 구간 안에 들어가지 않음"
    assert not holder.is_alive(), "붙잡혔던 다른 스레드의 호출이 돌아오지 못함"
    assert not holder_errors, f"바깥 호출의 마무리가 다른 스레드가 쥔 락을 풀어 그 호출이 실패함: {holder_errors}"


@pytest.mark.live
def test_live_dominant_major_matches_offline_estimate_within_one() -> None:
    """실제 API의 배포 비율로 정한 메이저와 내장 일정으로 어림한 오늘의 메이저는 1 넘게 벌어지지 않는다."""
    today = _generator._today()

    live = _chrome.dominant_major(_adapters.fetch_serving_releases())
    estimate = _generator._SCHEDULE.current_major(today)

    assert live is not None, "실제 API 응답에서 다수 메이저를 정하지 못함"
    assert abs(live - estimate) <= 1, f"{today}의 실제 다수 메이저 {live}와 추정 {estimate}의 차이가 1을 넘음"


@pytest.mark.live
def test_live_serving_releases_shape() -> None:
    """실제 API 응답은 다수 메이저 규칙이 기대는 모양이다. 고른 비율 그룹에는 pinnable release가 하나도 없다."""
    releases = _adapters.fetch_serving_releases()

    regular = [release for release in releases if not release.pinnable]
    assert regular, f"pinnable이 아닌 배포 중 release가 없음: {releases}"
    chosen_group = max(release.fraction_group for release in regular)
    pinned_in_group = [release for release in releases if release.fraction_group == chosen_group and release.pinnable]
    assert not pinned_in_group, f"고른 그룹 {chosen_group}에 pinnable release가 섞여 있음: {pinned_in_group}"
    out_of_range = [release for release in releases if not 0 <= release.fraction <= 1]
    assert not out_of_range, f"비율이 0과 1 사이가 아닌 release가 있음: {out_of_range}"
