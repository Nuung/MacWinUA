"""HeaderGenerator를 사용자가 부르는 대로 불러 출력이 실제 Chrome과 같은지 확인한다."""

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
    HANGUL,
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
# 이 맥의 Chrome 158이 창을 띄운 채 최상위 탐색에 보낸 헤더다.
HEADED_CAPTURE = CAPTURE_DIR / "chrome-158.0.8127.89-mac-headed-http.json"
# 헤더 대조에 쓰는 캡처의 이름 꼴이다. 창이 있는 Chrome이 HTTP/1.1(`http`)이나 Google 호스트로 HTTP/2(`h2`)로 보낸 헤더다.
# headless 캡처는 UA의 제품 토큰이 `HeadlessChrome`이라 기대값으로 쓰지 않는다(결함 대장의 「headless 때문인 차이」).
HEADED_CAPTURE_PATTERN = "chrome-*-mac-headed-{protocol}.json"
# Chrome이 Google 호스트에만 붙이는 헤더다. 다른 호스트로 가는 탐색에는 없어서 대조에서 뺀다.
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
# 두 캡처를 견줄 때 봐주는 차이는 이름을 박아 둔 이것뿐이다. 앞의 둘은 HTTP/1.1 연결에만, 뒤의 하나는 HTTP/2에만 있다.
HTTP1_ONLY_HEADERS = frozenset({"Host", "Connection"})
HTTP2_ONLY_HEADERS = frozenset({"Priority"})
# Chromium 소스의 UA 틀, 축소된 제품 토큰, 통합 플랫폼 토큰으로 손으로 만든 값이다.
MAC_USER_AGENT_158 = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
WIN_USER_AGENT_158 = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)


MAC_USER_AGENT_157 = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
)
# 비율 자리에 글자가 온, 필드 타입이 틀린 API 응답이다.
WRONG_FIELD_TYPE_BODY = json.dumps(
    {
        "releases": [{"version": "158.0.8127.37", "fraction": "절반", "fractionGroup": "156", "pinnable": False}],
        "nextPageToken": "",
    }
).encode()
# 다음 쪽 표 자리에 수가 온 API 응답이다.
WRONG_TOKEN_TYPE_BODY = json.dumps(
    {
        "releases": [{"version": "158.0.8127.37", "fraction": 1, "fractionGroup": "156", "pinnable": False}],
        "nextPageToken": 7,
    }
).encode()
SERVING_BODY = SERVING_FIXTURE.read_bytes()
# 시험이 띄운 스레드가 끝나기를 기다리는 상한(초)이다. 라이브러리가 멈추면 시험도 멈추지 않고 여기서 실패한다.
JOIN_TIMEOUT_SECONDS = 5.0
# 읽을 수 있는 응답 뒤에 공백을 1 MiB 붙여, 내용은 멀쩡하지만 크기가 상한을 넘는 본문이다.
TOO_LARGE_BODY = SERVING_BODY + b" " * (1024 * 1024)
# 여는 대괄호만 십만 겹 이어진 본문이다. JSON 해석기가 겹친 만큼 깊이 들어가다 `RecursionError`를 낸다.
DEEPLY_NESTED_BODY = b"[" * 100_000
# 새 프로세스에서 요청을 받기만 하고 답하지 않는 루프백 소켓을 API로 두고 온라인 호출을 한 뒤 끝낸다.
# 소켓 시간 제한을 길게 늘려, 조회 스레드가 프로세스 종료를 막으면 그 프로세스는 오래 끝나지 않는다.
# 인자는 캐시 디렉터리다. 호출이 낸 UA와, 소켓에 닿은 요청의 첫 낱말을 차례로 찍는다.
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
# 새 프로세스에서 조회 스레드를 띄우지 못하게 한 뒤 기본 `ua`를 부른다. DEBUG 로그 처리기는 처음 받은 로그에서 같은 `ua`를
# 같은 스레드에서 한 번, 다른 스레드에서 한 번 더 부르고 그 스레드가 끝나기를 기다린다. 다른 스레드의 호출이 남기는 로그가
# 이 처리기가 쥔 처리기 락에 막히지 않게, 그 호출 전에 로그 수준을 올려 둔다.
# 세 호출이 낸 UA를 끝난 차례대로 찍는다. 처리기가 부른 두 호출이 먼저 끝난다.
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
# 새 프로세스에서 닫힌 루프백 포트를 API로 두고 한 번 불러 첫 조회를 실패시킨 뒤, 억제 중인 생성기를 2초 동안 되풀이해 부른다.
# 그동안 0.5밀리초마다 시그널이 와서, 처리기가 같은 생성기를 다시 부른다. 호출 대부분이 락 안을 지나므로 되풀이가 창을 넓힌다.
# 락을 기다리는 동안에도 시그널 처리기가 돌므로, 처리기가 겹쳐 불리면 겹친 쪽은 아무것도 하지 않는다.
# 인자는 캐시 디렉터리다. 주 루프의 호출 수와 처리기가 부른 수를 찍는다.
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
# 새 프로세스에서 돌린 탐침이 끝나기를 기다리는 상한(초)이다. 넘기면 탐침이 멈춘 것으로 본다.
PROBE_TIMEOUT_SECONDS = 10.0


def run_probe(program: str, *arguments: str, stuck: str) -> subprocess.CompletedProcess[str]:
    """탐침 프로그램을 새 프로세스에서 돌려 결과를 돌려준다. 환경 변수는 시험이 바꿔 둔 그대로 넘긴다.

    상한 안에 끝나지 않으면 그 프로세스를 끝내고 `stuck`을 밝히며 시험을 실패시킨다. 멈춘 탐침이 시험 실행기를 멈추지 않는다.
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
        pytest.fail(f"{PROBE_TIMEOUT_SECONDS}초 안에 끝나지 않음: {stuck}")


def serving_body(major: int) -> bytes:
    """한 메이저가 모든 사용자에게 배포 중이라고 답하는 API 응답 본문을 만든다."""
    release = {"version": f"{major}.0.1.1", "fraction": 1, "fractionGroup": "1", "pinnable": False}
    return json.dumps({"releases": [release], "nextPageToken": ""}).encode()


# 캐시 시험에서 「지금」으로 고정하는 순간이다. 메이저를 정하는 날짜와는 따로 고정한다.
CACHE_NOW = datetime.datetime(2026, 11, 20, 12, 0, tzinfo=datetime.UTC)
CACHE_FILE_NAME = "chrome-stable-major.json"


def cache_body(major: Any, fetched_at: Any, schema: Any = 1) -> bytes:
    """메이저와 받은 시각이 든 캐시 파일 내용을 만든다. 시각은 UTC ISO 8601 문자열이다."""
    return json.dumps({"schema": schema, "major": major, "fetched_at": fetched_at}).encode()


# UTC로는 2026-11-29 저녁이고 한국에서는 이미 11-30 새벽인 순간이다.
FROZEN_INSTANT = datetime.datetime(2026, 11, 29, 18, 0, tzinfo=datetime.UTC)
KOREA_TIME = datetime.timezone(datetime.timedelta(hours=9))


class KoreaClock(datetime.datetime):
    """한국 시각대 컴퓨터에서 `FROZEN_INSTANT`에 멈춘 시계. 시각대를 주지 않으면 지역 시각을 돌려준다."""

    @classmethod
    def now(cls, tz: datetime.tzinfo | None = None) -> Self:
        local = FROZEN_INSTANT.astimezone(tz or KOREA_TIME)
        return cls(local.year, local.month, local.day, local.hour, tzinfo=tz)


class KoreaCalendar(datetime.date):
    """같은 순간의 지역 날짜를 돌려주는 달력."""

    @classmethod
    def today(cls) -> Self:
        local = FROZEN_INSTANT.astimezone(KOREA_TIME)
        return cls(local.year, local.month, local.day)


def assert_korean_value_error(error: BaseException) -> None:
    """잘못된 인자를 알리는 오류는 `ValueError`로도 잡히고 메시지가 한국어여야 한다."""
    assert isinstance(error, ValueError), f"오류가 ValueError가 아님: {type(error).__mro__}"
    assert HANGUL.search(str(error)), f"오류 메시지에 한글이 없음: {error}"


def pin_schedule_and_date(monkeypatch: pytest.MonkeyPatch, today: datetime.date) -> None:
    """일정과 날짜를 고정한다. 일정은 내장 자료가 아니라 저장소에 둔 Dash 고정 자료이고, 받아 둔 날짜는 2026-11-29다."""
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
    """R-002: UA는 Chromium 소스의 틀과 통합 플랫폼 토큰을 쓴다. 2026-11-29의 다수 메이저는 158이다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))

    user_agent = _generator.HeaderGenerator(offline=True).user_agent(platform)

    assert user_agent == expected, f"{platform} UA가 Chromium 소스로 만든 값과 다름: {user_agent}"


def test_r003_generator_sec_ch_ua_matches_captured_chrome(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-003: `sec-ch-ua`는 같은 메이저의 실제 Chrome이 보낸 값과 글자까지 같다."""
    captured = dict(json.loads(HEADED_CAPTURE.read_text(encoding="utf-8"))["headers"])
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))

    headers = _generator.HeaderGenerator(offline=True).get_headers("mac")

    assert headers["sec-ch-ua"] == captured["sec-ch-ua"], f"sec-ch-ua가 Chrome 158 캡처와 다름: {headers['sec-ch-ua']}"


# R-042: 고치기 전에는 158 캡처 두 개와 날짜 2026-11-29에 묶여 새로 받은 캡처를 견주지 않았다.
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
    """R-004, R-033: 헤더의 집합, 순서, 값은 실제 Chrome이 최상위 탐색에 보낸 것과 같다.

    저장소의 캡처마다, 받은 시각의 UTC 날짜를 오늘로 두고 받은 Chrome의 메이저를 `version`으로 주어 견준다.
    집합과 순서와 값은 HTTP/2 캡처와, 이름의 대소문자는 HTTP/1.1 캡처와 견준다.
    캡처는 모두 `--accept-lang=en-US,en`으로 받아 `Accept-Language`도 그대로 견준다.
    """
    record = json.loads(capture.read_text(encoding="utf-8"))
    major = int(record["chrome_version"].split(".")[0])
    captured_on = datetime.datetime.fromisoformat(record["captured_at"]).astimezone(datetime.UTC).date()
    pin_schedule_and_date(monkeypatch, captured_on)
    # 새 메이저의 stable 날짜 바로 뒤에 받은 캡처는 지연 때문에 일정이 아직 옛 메이저를 낸다.
    # 그 메이저가 다수가 되는 날까지 오늘을 미뤄 견준다(지연은 며칠이라 30일이면 넉넉함).
    for _ in range(30):
        if _generator._SCHEDULE.current_major(captured_on) >= major:
            break
        captured_on += datetime.timedelta(days=1)
    pin_schedule_and_date(monkeypatch, captured_on)

    headers = _generator.HeaderGenerator(offline=True).get_headers("mac", version=major)

    if protocol == "h2":
        # HTTP/2의 이름은 모두 소문자다. `:`로 시작하는 유사 헤더는 요청 줄에 해당해 뺀다.
        sent_over_h2 = [
            (name, value)
            for name, value in record["headers"]
            if not name.startswith(":") and name not in GOOGLE_HOST_ONLY_HEADERS
        ]
        assert len(sent_over_h2) == 13, f"HTTP/2 캡처에서 견줄 헤더가 13개가 아님: {len(sent_over_h2)}개"
        lowered = [(name.lower(), value) for name, value in headers.items()]
        assert lowered == sent_over_h2, f"헤더의 집합, 순서, 값이 HTTP/2 캡처와 다름: {lowered}"
    else:
        sent_over_http1 = [(name, value) for name, value in record["headers"] if name not in HTTP1_ONLY_HEADERS]
        cased = [(name, value) for name, value in headers.items() if name not in HTTP2_ONLY_HEADERS]
        assert cased == sent_over_http1, f"이름의 대소문자나 값이 HTTP/1.1 캡처와 다름: {cased}"


@pytest.mark.parametrize("platform", ["mac", "win"])
def test_r034_generator_never_emits_empty_header(platform: _chrome.Platform, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-034: 어느 플랫폼, 어느 메이저에서도 이름이나 값이 빈 헤더를 내지 않는다. 이어진 세 메이저에서 본다."""
    generator = _generator.HeaderGenerator(offline=True)
    # 각 날짜는 157, 158, 159가 stable이 되고 7일, 12일, 12일 지난 때다. 엿새를 넘겼고 다음 메이저는 아직이라 그 메이저가 다수다.
    for today, major in [
        (datetime.date(2026, 11, 10), 157),
        (datetime.date(2026, 11, 29), 158),
        (datetime.date(2026, 12, 20), 159),
    ]:
        pin_schedule_and_date(monkeypatch, today)

        headers = generator.get_headers(platform)

        assert f"Chrome/{major}.0.0.0" in headers["User-Agent"], f"{today}의 메이저가 다름(기대 {major}): {headers['User-Agent']}"
        empty = [name for name, value in headers.items() if not name.strip() or not value.strip()]
        assert not empty, f"{platform} {major}에서 이름이나 값이 빈 헤더가 있음: {empty}"


def test_generator_windows_headers_differ_only_in_ua_and_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows 헤더는 mac과 이름, 순서가 같고 값은 `User-Agent`와 `sec-ch-ua-platform`만 다르다.

    `"Windows"`는 Chromium 소스의 값이다(`GetPlatformForUAMetadata`).
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    mac = generator.get_headers("mac")
    win = generator.get_headers("win")

    assert list(win) == list(mac), f"Windows 헤더의 이름이나 순서가 mac과 다름: {list(win)}"
    differing = {name: win[name] for name in win if win[name] != mac[name]}
    assert differing == {"sec-ch-ua-platform": '"Windows"', "User-Agent": WIN_USER_AGENT_158}, (
        f"mac과 값이 다른 Windows 헤더가 플랫폼 이름과 UA 둘이 아님: {differing}"
    )


def test_get_headers_result_can_be_mutated_without_affecting_next_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """돌려받은 헤더를 고치거나 지워도 다음 호출의 결과는 그대로다. 호출마다 새 사전을 받는다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    first = generator.get_headers("mac")
    first["User-Agent"] = "고친 값"
    del first["Priority"]
    first["X-Added"] = "1"
    second = generator.get_headers("mac")

    assert second is not first, "두 호출이 같은 사전 객체를 돌려줌"
    assert second["User-Agent"] == MAC_USER_AGENT_158, f"앞 결과에 쓴 값이 다음 호출에 남음: {second['User-Agent']}"
    assert second.get("Priority") == "u=0, i", f"앞 결과에서 지운 헤더가 다음 호출에서 달라짐: {second.get('Priority')}"
    assert "X-Added" not in second, "앞 결과에 더한 헤더가 다음 호출에 남음"


def test_r029_generator_extra_headers_replace_case_insensitively(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-029: 추가 헤더는 이름의 대소문자를 가리지 않고 병합한다.

    같은 이름이 있으면 그 자리에서 사용자가 준 이름과 값으로 바뀌어 헤더 하나로 남고, 새 이름은 끝에 붙는다.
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
    ], f"덮어쓴 헤더가 제자리에 하나로 남지 않았거나 새 헤더가 끝에 붙지 않음: {list(headers)}"
    assert headers["accept-encoding"] == "gzip, deflate", f"덮어쓴 값이 아님: {headers['accept-encoding']}"
    assert headers["X-Request-Id"] == "abc", f"새 헤더의 값이 다름: {headers['X-Request-Id']}"
    assert headers["User-Agent"] == MAC_USER_AGENT_158, f"건드리지 않은 헤더가 바뀜: {headers['User-Agent']}"


@pytest.mark.parametrize(
    "blank",
    [
        pytest.param("", id="empty"),
        pytest.param("  ", id="spaces"),
        pytest.param("\t", id="tab"),
    ],
)
def test_generator_extra_header_with_empty_value_removes_it(blank: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """추가 헤더의 값이 빈 문자열이거나 공백뿐이면 그 이름의 헤더를 뺀다. 그런 값의 헤더는 새 이름이어도 내지 않는다."""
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
    ], f"빈 값이나 공백뿐인 값을 준 헤더가 빠지지 않았거나 다른 헤더가 달라짐: {list(headers)}"


@pytest.mark.parametrize(
    "extra_headers",
    [
        pytest.param([("X-Request-Id", "abc")], id="not-mapping"),
        # 비어 있어 거짓으로 읽히는 값도 매핑이 아니면 거부한다. 주지 않은 것으로 보는 값은 `None`뿐이다.
        pytest.param([], id="empty-not-mapping"),
        pytest.param({1: "abc"}, id="non-str-name"),
        pytest.param({"X-Request-Id": 1}, id="non-str-value"),
        pytest.param({"": "abc"}, id="empty-name"),
        pytest.param({" \t": "abc"}, id="blank-name"),
    ],
)
def test_generator_rejects_malformed_extra_headers(extra_headers: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """추가 헤더는 이름과 값이 문자열인 매핑만 받는다. 매핑이 아니거나, 이름이나 값이 문자열이 아니거나, 이름이 비면 거부한다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    with pytest.raises(_chrome.UAError) as caught:
        generator.get_headers("mac", extra_headers=extra_headers)

    assert_korean_value_error(caught.value)
    assert "extra_headers" in str(caught.value), f"어느 인자가 잘못됐는지 알리지 않음: {caught.value}"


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
        # 줄바꿈뿐인 값도 헤더를 빼라는 공백 값으로 보지 않고 거부한다.
        pytest.param({"Priority": "\n"}, id="value-only-lf"),
    ],
)
def test_generator_rejects_extra_header_with_line_break(extra_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    """추가 헤더의 이름이나 값에 줄바꿈(CR, LF)이나 NUL 문자가 있으면 거부한다.

    그대로 내보내면 받는 HTTP 라이브러리에 따라 사용자가 뜻하지 않은 헤더 줄이 요청에 끼어들 수 있다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    with pytest.raises(_chrome.UAError) as caught:
        generator.get_headers("mac", extra_headers=extra_headers)

    assert_korean_value_error(caught.value)
    assert "extra_headers" in str(caught.value), f"어느 인자가 잘못됐는지 알리지 않음: {caught.value}"
    assert "줄바꿈" in str(caught.value), f"줄바꿈 때문이라고 알리지 않음: {caught.value}"


@pytest.mark.parametrize(
    "extra_headers",
    [
        pytest.param({"X-Request-Id:": "abc"}, id="name-colon"),
        pytest.param({"X Request Id": "abc"}, id="name-space"),
        pytest.param({"X(Request)Id": "abc"}, id="name-delimiter"),
        pytest.param({"X-Request-Id\x0b": "abc"}, id="name-vertical-tab"),
        pytest.param({"X-Request-Id\x0c": "abc"}, id="name-form-feed"),
        pytest.param({"X-Request-Id\x7f": "abc"}, id="name-delete"),
        # token은 ASCII 글자만이다. 한글도 글자와 숫자로 치는 검사로는 걸러지지 않는다.
        pytest.param({"X-요청": "abc"}, id="name-non-ascii"),
        pytest.param({"X-Request-Id": "abc\x0bdef"}, id="value-vertical-tab"),
        pytest.param({"X-Request-Id": "abc\x0cdef"}, id="value-form-feed"),
        pytest.param({"X-Request-Id": "abc\x1bdef"}, id="value-escape"),
        pytest.param({"X-Request-Id": "abc\x7f"}, id="value-delete"),
    ],
)
def test_generator_rejects_extra_header_with_non_token_name_or_control_character_in_value(
    extra_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """추가 헤더의 이름은 HTTP가 정한 token 글자만 받고, 값에는 탭 말고 제어 문자가 없어야 한다.

    이름에 콜론이나 공백이 끼면 받는 쪽이 헤더 줄을 다르게 자르고, 제어 문자는 받는 쪽마다 다르게 읽는다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    with pytest.raises(_chrome.UAError) as caught:
        generator.get_headers("mac", extra_headers=extra_headers)

    assert_korean_value_error(caught.value)
    assert "extra_headers" in str(caught.value), f"어느 인자가 잘못됐는지 알리지 않음: {caught.value}"


class ChangingHeaders(Mapping[str, str]):
    """처음 읽을 때는 멀쩡한 값을, 그다음부터는 줄바꿈이 든 값을 내는 추가 헤더 매핑. 검사한 값과 내보낸 값이 다르면 드러난다."""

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
    """추가 헤더는 한 번만 읽어 둔 값을 검사하고 그 값을 그대로 얹는다. 검사한 뒤에 바뀐 값이 헤더로 나가지 않는다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    headers = generator.get_headers("mac", extra_headers=ChangingHeaders())

    assert headers.get("X-Request-Id") == "abc", f"검사한 값이 아닌, 다시 읽은 값을 헤더로 냄: {headers.get('X-Request-Id')!r}"


def test_generator_accepts_extra_header_with_every_token_character_and_tab_in_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """token에 드는 글자는 문장 부호까지 모두 이름에 쓸 수 있고, 값 안의 탭과 공백은 그대로 둔다.

    이름에 쓴 문장 부호 열다섯 개는 RFC 9110의 `tchar` 정의에서 옮겼다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)
    name = "!#$%&'*+-.^_`|~09AZaz"

    headers = generator.get_headers("mac", extra_headers={name: "a\tb c"})

    assert headers.get(name) == "a\tb c", f"token 글자로 된 이름과 탭이 든 값을 그대로 내지 않음: {headers}"


@pytest.mark.parametrize(
    ("today", "major"),
    [
        # 표본 안의 날짜다. 기대값은 그날 실제로 다수였던 메이저다(Version History API의 배포 비율 이력).
        pytest.param(datetime.date(2026, 9, 28), 154, id="2026-09-28"),
        pytest.param(datetime.date(2026, 10, 22), 155, id="2026-10-22"),
        pytest.param(datetime.date(2026, 10, 26), 156, id="2026-10-26"),
        pytest.param(datetime.date(2026, 11, 20), 157, id="2026-11-20"),
        pytest.param(datetime.date(2026, 11, 24), 158, id="2026-11-24"),
        pytest.param(datetime.date(2026, 11, 29), 158, id="2026-11-29"),
        # 표본 밖의 날짜다. Dash 일정에서 엿새 전까지 stable이 된 마지막 메이저를 손으로 찾았다.
        # 연말에는 간격이 3주와 4주로 늘어나 159는 12-08, 160은 01-05, 161은 01-19에 stable이 된다.
        pytest.param(datetime.date(2027, 1, 6), 159, id="2027-01-06"),
        pytest.param(datetime.date(2027, 1, 20), 160, id="2027-01-20"),
    ],
)
def test_r001_r032_generator_default_major_follows_schedule(
    today: datetime.date, major: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-001, R-032: 버전을 주지 않으면 출시 일정과 오늘 날짜로 정한 메이저를 쓴다.

    낡은 고정 목록이나 4주 주기 산술이 아니라 일정표를 따르고, stable이 된 뒤 다수가 되기까지의 지연을 뺀다.
    """
    pin_schedule_and_date(monkeypatch, today)

    user_agent = _generator.HeaderGenerator(offline=True).user_agent("mac")

    expected = MAC_USER_AGENT_158.replace("Chrome/158.0.0.0", f"Chrome/{major}.0.0.0")
    assert user_agent == expected, f"{today}의 기본 메이저가 다름(기대 {major}): {user_agent}"


@pytest.mark.usefixtures("online")
def test_r022_generator_ignores_early_stable_major(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-022: 온라인에서는 배포 비율이 가장 큰 메이저를 쓴다. 극소수에게만 풀린 조기 stable 메이저를 최신으로 여기지 않는다.

    가짜 API는 2026-11-29의 실제 응답을 낸다. 맨 위 버전은 159지만 158 계열의 비율 합이 0.995다.
    날짜는 일정 추정이 157인 2026-11-20으로 고정해, 158이 추정이 아니라 API에서 온 값임을 본다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert fake_api.requests, "온라인인데 API에 묻지 않음"
    assert user_agent == MAC_USER_AGENT_158, f"배포 비율이 가장 큰 158이 아님(추정은 157, 조기 stable은 159): {user_agent}"


@pytest.mark.usefixtures("online")
def test_r013_generator_queries_win64_stable_serving_releases(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-013: API에는 win64 stable 채널의 배포 중인 release만 묻는다.

    라이브러리가 내는 Windows UA가 `Win64; x64`라서 플랫폼은 win64이고, `endtime=none`은 배포가 끝나지 않은 것만 고른다.
    가짜 API는 이 경로가 아니면 404를 내므로, 다른 곳에 물으면 158을 얻지 못한다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))

    user_agent = _generator.HeaderGenerator().user_agent("win")

    targets = [request.target for request in fake_api.requests]
    assert targets == ["/v1/chrome/platforms/win64/channels/stable/versions/all/releases?filter=endtime=none&pageSize=100"], (
        f"API에 보낸 요청의 경로와 질의가 다름: {targets}"
    )
    assert user_agent == WIN_USER_AGENT_158, f"그 응답으로 정한 메이저 158의 UA가 아님: {user_agent}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    "response",
    [
        pytest.param(CannedResponse(b'{"error": {"code": 404, "status": "NOT_FOUND"}}', status=404), id="http-404"),
        pytest.param(CannedResponse(b'{"error": {"code": 500, "status": "INTERNAL"}}', status=500), id="http-500"),
        pytest.param(CannedResponse("<html>점검 중</html>".encode()), id="not-json"),
        pytest.param(CannedResponse(b"[]"), id="json-list"),
        pytest.param(CannedResponse(b"{}"), id="json-without-releases"),
        pytest.param(CannedResponse(WRONG_FIELD_TYPE_BODY), id="wrong-field-type"),
        pytest.param(CannedResponse(WRONG_TOKEN_TYPE_BODY), id="wrong-token-type"),
        # 본문을 절반만 보내고 연결을 닫는다. 길이는 온전한 본문의 것을 적는다.
        pytest.param(
            CannedResponse(SERVING_BODY[: len(SERVING_BODY) // 2], declared_length=len(SERVING_BODY)), id="cut-mid-response"
        ),
        pytest.param(CannedResponse(TOO_LARGE_BODY), id="too-large"),
        pytest.param(CannedResponse(DEEPLY_NESTED_BODY), id="deeply-nested"),
        # 메이저가 4001자리면 UA가 4천 글자를 넘는다. 메이저는 1부터 9999까지만 받는다.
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
    """R-023, R-028: API가 오류를 내거나 읽을 수 없는 응답을 줘도 예외가 사용자 코드로 새지 않고 일정 추정을 쓴다.

    실패한 까닭은 한국어 DEBUG 로그로만 남긴다. WARNING 이상으로 내면 로깅을 설정하지 않은 사용자의 stderr에 찍힌다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [response]
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert fake_api.requests, "API에 묻지 않아 오류 경로를 지나지 않음"
    assert user_agent == MAC_USER_AGENT_157, f"API 응답을 쓸 수 없을 때 2026-11-20의 일정 추정 157이 아님: {user_agent}"
    assert caplog.records, "실패한 까닭을 로그로 남기지 않음"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"WARNING 이상의 로그가 있음: {loud}"
    not_korean = [record.getMessage() for record in caplog.records if not HANGUL.search(record.getMessage())]
    assert not not_korean, f"한글이 없는 로그 메시지가 있음: {not_korean}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize("status", [301, 302, 307])
def test_generator_does_not_follow_api_redirect(
    status: int, fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """API 응답이 리다이렉트면 따라가지 않고 조회 실패로 보아 일정 추정을 쓴다. 옮겨 가라는 곳에는 요청을 보내지 않는다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [CannedResponse(b"", status=status, location=f"{fake_api.base_url}/moved")]
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    targets = [request.target for request in fake_api.requests]
    assert not [target for target in targets if target.startswith("/moved")], f"리다이렉트를 따라감: {targets}"
    assert len(targets) == 1, f"API에 한 번 묻지 않음: {targets}"
    assert user_agent == MAC_USER_AGENT_157, f"리다이렉트를 실패로 보지 않아 일정 추정 157이 아님: {user_agent}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"WARNING 이상의 로그가 있음: {loud}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize("status", [404, 500, 301])
def test_r037_generator_closes_api_error_response(
    status: int, fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-037: API가 HTTP 오류나 리다이렉트로 답하면 그 오류 응답을 닫고 일정 추정을 쓴다.

    닫지 않은 오류 응답은 Python 3.14부터 가비지 수집 때 ResourceWarning을 낸다. 조회가 올린 오류를 붙잡아 닫혔는지 본다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [CannedResponse(b"{}", status=status, location=f"{fake_api.base_url}/moved")]
    raised = record_http_errors(monkeypatch)

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert user_agent == MAC_USER_AGENT_157, f"HTTP {status} 응답인데 2026-11-20의 일정 추정 157이 아님: {user_agent}"
    assert [error.code for error in raised] == [status], f"조회가 HTTP {status} 오류를 한 번 올리지 않음: {raised}"
    assert raised[0].closed, f"HTTP {status} 오류 응답을 닫지 않음"


@pytest.mark.usefixtures("online")
def test_generator_logs_api_success_at_debug(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """API의 배포 비율로 메이저를 정하면 그 메이저를 한국어 DEBUG 로그로 남긴다. 추정을 쓴다는 로그는 없다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert user_agent == MAC_USER_AGENT_158, f"API의 다수 메이저 158을 쓰지 않음: {user_agent}"
    succeeded = [message for message in caplog.messages if "158" in message and HANGUL.search(message)]
    assert succeeded, f"API에서 정한 메이저 158을 로그로 남기지 않음: {caplog.messages}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"WARNING 이상의 로그가 있음: {loud}"
    estimated = [message for message in caplog.messages if "추정" in message]
    assert not estimated, f"API 값을 썼는데 추정을 쓴다는 로그가 있음: {estimated}"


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
    """API가 답했지만 그 응답으로 다수 메이저를 정할 수 없으면 일정 추정을 쓰고, 그렇게 했다는 것을 한국어 DEBUG 로그로 남긴다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    fake_api.responses = [CannedResponse(json.dumps({"releases": releases, "nextPageToken": ""}).encode())]
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert fake_api.requests, "API에 묻지 않음"
    assert user_agent == MAC_USER_AGENT_157, f"다수 메이저를 정할 수 없을 때 2026-11-20의 일정 추정 157이 아님: {user_agent}"
    estimated = [message for message in caplog.messages if "추정" in message and HANGUL.search(message)]
    assert estimated, f"추정을 쓰게 된 까닭을 로그로 남기지 않음: {caplog.messages}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"WARNING 이상의 로그가 있음: {loud}"


@pytest.mark.usefixtures("online")
def test_r014_api_request_user_agent_has_package_version(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-014: API에 보내는 요청은 누가 보냈는지 알 수 있게 패키지 이름, 설치된 버전, 저장소 주소를 User-Agent에 적는다.

    버전은 코드에 박아 둔 글자가 아니라 `pyproject.toml`의 버전과 같아야 한다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    version = pyproject_value(load_pyproject(), "project", "version")

    _generator.HeaderGenerator().user_agent("mac")

    sent = [request.headers.get("user-agent") for request in fake_api.requests]
    assert sent == [f"macwinua/{version} (+https://github.com/Nuung/MacWinUA)"], f"API 요청의 User-Agent가 다름: {sent}"


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    ("today", "live", "estimate", "expected"),
    [
        # 고정 일정은 2026-11-29에 받아 둔 것이고, 그날의 추정은 158이다.
        pytest.param(datetime.date(2026, 11, 29), 160, 158, 158, id="two-ahead-is-distrusted"),
        pytest.param(datetime.date(2026, 11, 29), 156, 158, 158, id="two-behind-is-distrusted"),
        pytest.param(datetime.date(2026, 11, 29), 159, 158, 159, id="one-ahead-is-trusted"),
        pytest.param(datetime.date(2026, 11, 29), 157, 158, 157, id="one-behind-is-trusted"),
        # 받아 둔 날에서 180일째는 2027-05-28이다. 169가 05-11에, 170이 05-25에 stable이 되므로 엿새 지연을 빼면 추정은 169다.
        pytest.param(datetime.date(2027, 5, 28), 171, 169, 169, id="day-180-is-distrusted"),
        pytest.param(datetime.date(2027, 5, 29), 171, 169, 171, id="day-181-is-trusted"),
        # 받아 둔 날보다 앞선 날짜는 컴퓨터 시계가 틀린 경우다. API는 시계와 상관없이 지금 상태를 알려 주므로 그 값을 쓴다.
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
    """내장 일정을 받아 둔 날부터 180일 안에는, API가 알려 준 메이저가 일정 추정과 2 이상 다르면 믿지 않고 추정을 쓴다.

    그 기간의 일정표는 실제 출시와 맞아 추정이 1 넘게 틀리지 않는다. 크게 다른 값은 API 쪽이 이상한 것으로 본다.
    기간이 지나면 일정표가 낡았을 수 있어 API 값을 그대로 쓴다. 믿지 않은 까닭은 한국어 DEBUG 로그로 남긴다.
    """
    pin_schedule_and_date(monkeypatch, today)
    fake_api.responses = [CannedResponse(serving_body(live))]
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")

    assert fake_api.requests, "API에 묻지 않음"
    wanted = MAC_USER_AGENT_158.replace("Chrome/158.0.0.0", f"Chrome/{expected}.0.0.0")
    assert user_agent == wanted, (
        f"{today}에 API가 {live}, 추정이 {estimate}일 때 쓴 메이저가 기대({expected})와 다름: {user_agent}"
    )
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"WARNING 이상의 로그가 있음: {loud}"
    explained = [
        message
        for message in (record.getMessage() for record in caplog.records)
        if str(live) in message and str(estimate) in message and HANGUL.search(message)
    ]
    if expected == live:
        assert not explained, f"API 값을 믿었는데 믿지 않았다는 로그가 있음: {explained}"
    else:
        assert explained, f"API 값을 믿지 않은 까닭(두 메이저 {live}, {estimate})을 로그로 남기지 않음: {caplog.messages}"


@pytest.mark.usefixtures("online")
def test_r015_generator_reuses_cache_across_instances(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-015: 캐시를 둘 디렉터리를 생성자에서 받는다. 같은 디렉터리를 쓰는 다음 인스턴스는 API에 다시 묻지 않는다.

    디렉터리는 문자열로도 경로 객체로도 받고, 아직 없으면 위 디렉터리까지 만든다.
    날짜의 추정은 157이라서, 둘째 인스턴스의 158은 캐시에서 온 값이다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    cache_dir = tmp_path / "new" / "cache"

    first = _generator.HeaderGenerator(cache_dir=str(cache_dir)).user_agent("mac")
    written = {path.name: json.loads(path.read_text(encoding="utf-8")) for path in tmp_path.rglob("*") if path.is_file()}
    second = _generator.HeaderGenerator(cache_dir=cache_dir).user_agent("mac")

    assert first == MAC_USER_AGENT_158, f"첫 인스턴스가 API의 다수 메이저 158을 쓰지 않음: {first}"
    assert written == {CACHE_FILE_NAME: {"schema": 1, "major": 158, "fetched_at": "2026-11-20T12:00:00+00:00"}}, (
        f"받은 디렉터리에 메이저와 받은 시각을 적은 캐시 파일 하나를 쓰지 않음: {written}"
    )
    assert second == MAC_USER_AGENT_158, f"둘째 인스턴스가 캐시의 158을 쓰지 않음: {second}"
    assert len(fake_api.requests) == 1, f"둘째 인스턴스가 캐시를 두고 API에 다시 물음: 요청 {len(fake_api.requests)}번"


@pytest.mark.usefixtures("online")
def test_r015_generator_default_cache_dir_per_platform(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-015: 캐시 디렉터리를 주지 않으면 운영체제의 관례에 맞는 사용자 캐시 디렉터리를 쓴다.

    지금 돌고 있는 운영체제의 경우만 본다. 홈과 캐시 위치를 가리키는 환경 변수를 임시 디렉터리로 돌려 두고,
    캐시 파일이 그 아래 관례에 맞는 자리에 생기는지, 다음 인스턴스가 그 캐시를 쓰는지 본다.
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

    assert first == MAC_USER_AGENT_158, f"첫 인스턴스가 API의 다수 메이저 158을 쓰지 않음: {first}"
    assert written == [conventional / CACHE_FILE_NAME], (
        f"{sys.platform}의 관례에 맞는 자리에 캐시 파일 하나를 쓰지 않음: {written}"
    )
    assert second == MAC_USER_AGENT_158, f"둘째 인스턴스가 캐시의 158을 쓰지 않음: {second}"
    assert len(fake_api.requests) == 1, (
        f"둘째 인스턴스가 기본 위치의 캐시를 두고 API에 다시 물음: 요청 {len(fake_api.requests)}번"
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
        # R-026: 메이저 자리에 정수가 아닌 값이 있다.
        pytest.param(cache_body("156", "2026-11-20T11:00:00+00:00"), id="major-is-a-string"),
        pytest.param(cache_body(True, "2026-11-20T11:00:00+00:00"), id="major-is-a-bool"),
        # R-024: 받은 시각 자리에 시각으로 읽을 수 없는 값이 있다.
        pytest.param(cache_body(156, 1795176000), id="fetched-at-is-a-number"),
        pytest.param(cache_body(156, "어제"), id="fetched-at-is-not-a-time"),
        pytest.param(cache_body(156, "2026-11-20T11:00:00"), id="fetched-at-without-timezone"),
        # R-025: 받은 시각이 고정한 「지금」보다 1초 뒤다.
        pytest.param(cache_body(156, "2026-11-20T12:00:01+00:00"), id="fetched-at-in-future"),
        # 메이저는 1부터 9999까지만 받는다.
        pytest.param(cache_body(0, "2026-11-20T11:00:00+00:00"), id="major-zero"),
        pytest.param(cache_body(10000, "2026-11-20T11:00:00+00:00"), id="major-over-9999"),
    ],
)
def test_r024_r025_r026_generator_ignores_bad_cache_file(
    content: bytes, fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-024, R-025, R-026: 캐시 파일이 깨졌거나 모양이나 타입이 틀렸거나 시각이 미래면 예외 없이 무시하고 API에 묻는다.

    경우마다 바른 캐시(메이저 156, 한 시간 전에 받음)에서 한 군데만 틀리게 했다. 받은 값으로 캐시를 바르게 다시 쓴다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    cache_file = tmp_path / CACHE_FILE_NAME
    cache_file.write_bytes(content)

    user_agent = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")

    assert len(fake_api.requests) == 1, f"쓸 수 없는 캐시인데 API에 한 번 묻지 않음: 요청 {len(fake_api.requests)}번"
    assert user_agent == MAC_USER_AGENT_158, f"API의 다수 메이저 158이 아님: {user_agent}"
    rewritten = json.loads(cache_file.read_text(encoding="utf-8"))
    assert rewritten == {"schema": 1, "major": 158, "fetched_at": "2026-11-20T12:00:00+00:00"}, (
        f"쓸 수 없던 캐시를 받은 값으로 다시 쓰지 않음: {rewritten}"
    )


# 한 시간 전에 받은 메이저 156을 적은, 그대로 읽으면 쓰이는 캐시 내용이다.
USABLE_CACHE = cache_body(156, "2026-11-20T11:00:00+00:00")


def plant_fifo(path: pathlib.Path, elsewhere: pathlib.Path) -> list[int]:
    """캐시 파일 자리에 쓰는 쪽이 없는 FIFO를 만든다. 그냥 열면 쓰는 쪽이 생길 때까지 멈춘다."""
    os.mkfifo(path)
    return []


def plant_fifo_with_content(path: pathlib.Path, elsewhere: pathlib.Path) -> list[int]:
    """캐시 파일 자리에 쓸 수 있는 캐시 내용이 들어 있는 FIFO를 만든다. 닫을 파일 서술자를 돌려준다."""
    os.mkfifo(path)
    reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    writer = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
    os.write(writer, USABLE_CACHE)
    return [writer, reader]


def plant_large_file(path: pathlib.Path, elsewhere: pathlib.Path) -> list[int]:
    """캐시 파일 자리에 내용은 쓸 수 있지만 뒤에 공백을 붙여 4 KiB를 한 바이트 넘긴 파일을 만든다."""
    path.write_bytes(USABLE_CACHE + b" " * (4097 - len(USABLE_CACHE)))
    return []


def plant_symlink(path: pathlib.Path, elsewhere: pathlib.Path) -> list[int]:
    """캐시 파일 자리에, 다른 곳에 있는 쓸 수 있는 캐시 파일을 가리키는 링크를 만든다."""
    elsewhere.write_bytes(USABLE_CACHE)
    path.symlink_to(elsewhere)
    return []


@pytest.mark.usefixtures("online")
@pytest.mark.parametrize(
    "plant",
    [
        pytest.param(plant_fifo, id="fifo", marks=pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO가 없는 운영체제")),
        pytest.param(
            plant_fifo_with_content,
            id="fifo-with-content",
            marks=pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO가 없는 운영체제"),
        ),
        pytest.param(plant_large_file, id="over-4-kib"),
        pytest.param(
            plant_symlink,
            id="symlink",
            marks=pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="링크를 따라가지 않고 여는 플래그가 없는 운영체제"),
        ),
    ],
)
def test_generator_ignores_cache_path_that_is_not_a_small_regular_file(
    plant: Callable[[pathlib.Path, pathlib.Path], list[int]],
    fake_api: FakeVersionHistoryApi,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """캐시 파일 자리에 일반 파일이 아닌 것이나 4 KiB를 넘는 파일이 있으면 멈추지도 따라가지도 않고 무시한다. 그리고 API에 묻는다.

    FIFO, 큰 파일, 다른 곳을 가리키는 링크를 놓는다. 읽기만 하면 쓸 수 있는 내용(메이저 156)이 든 경우도 무시해야 한다.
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

    assert len(fake_api.requests) == 1, f"쓸 수 없는 캐시 자리를 두고 API에 한 번 묻지 않음: 요청 {len(fake_api.requests)}번"
    assert user_agent == MAC_USER_AGENT_158, f"API의 다수 메이저 158이 아님: {user_agent}"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows는 디렉터리 권한을 이 방식으로 나타내지 않음")
@pytest.mark.usefixtures("online")
def test_generator_creates_cache_dir_only_for_the_user(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """캐시 디렉터리가 없어 새로 만들 때는 사용자만 읽고 쓰고 들어갈 수 있게(0700) 만든다.

    다른 사용자가 그 안에 캐시 파일을 놓거나 바꾸지 못하게 한다. umask와 상관없이 같은 권한인지 보려고 umask를 022로 둔다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    cache_dir = tmp_path / "new" / "cache"
    previous_umask = os.umask(0o022)
    try:
        _generator.HeaderGenerator(cache_dir=cache_dir).user_agent("mac")
    finally:
        os.umask(previous_umask)

    assert len(fake_api.requests) == 1, f"API에 한 번 묻지 않음: 요청 {len(fake_api.requests)}번"
    mode = stat.S_IMODE(cache_dir.stat().st_mode)
    assert mode == 0o700, f"새로 만든 캐시 디렉터리의 권한이 0700이 아님: {oct(mode)}"


@pytest.mark.usefixtures("online")
def test_r010_generator_keeps_previous_cache_file_when_replace_fails(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-010: 캐시는 다른 이름으로 다 쓴 뒤 이름을 바꿔 넣는다. 이름 바꾸기가 실패해도 있던 캐시 파일은 그대로다.

    유효 기간을 0으로 두어 캐시가 있어도 API에 묻고 새로 쓰게 한다. 쓰지 못해도 예외는 없고, 받은 메이저는 그대로 쓴다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    cache_file = tmp_path / CACHE_FILE_NAME
    previous = cache_body(157, "2026-11-20T11:00:00+00:00")
    cache_file.write_bytes(previous)

    def refuse_to_replace(source: Any, destination: Any) -> None:
        raise OSError(f"이름을 바꿀 수 없게 해 둠: {source} -> {destination}")

    monkeypatch.setattr(os, "replace", refuse_to_replace)

    user_agent = _generator.HeaderGenerator(cache_dir=tmp_path, cache_ttl=datetime.timedelta(0)).user_agent("mac")

    assert len(fake_api.requests) == 1, f"유효 기간이 0인데 API에 한 번 묻지 않음: 요청 {len(fake_api.requests)}번"
    assert user_agent == MAC_USER_AGENT_158, f"캐시를 쓰지 못했을 때 API에서 받은 158을 쓰지 않음: {user_agent}"
    assert cache_file.read_bytes() == previous, f"이름 바꾸기가 실패했는데 있던 캐시 파일이 달라짐: {cache_file.read_bytes()!r}"
    left = sorted(path.name for path in tmp_path.iterdir())
    assert left == [CACHE_FILE_NAME], f"쓰다 만 임시 파일이 캐시 디렉터리에 남음: {left}"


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
    """R-061: 캐시 디렉터리 경로에 NUL이나 외톨이 대리 글자가 있어 캐시를 쓰지 못해도 API에서 받은 메이저를 쓴다.

    조회 실패 억제도 걸지 않는다. 유효 기간을 0으로 두어, 억제가 걸리면 둘째 호출은 API에 묻지 않고 일정 추정 157을 낸다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    generator = _generator.HeaderGenerator(cache_dir=tmp_path / name, cache_ttl=datetime.timedelta(0))

    user_agents = [generator.user_agent("mac") for _ in range(2)]

    assert user_agents == [MAC_USER_AGENT_158] * 2, f"캐시 경로를 쓸 수 없을 때 API의 다수 메이저 158을 버림: {user_agents}"
    assert len(fake_api.requests) == 2, (
        f"캐시를 쓰지 못한 조회 뒤 조회 실패 억제가 걸려 다시 묻지 않음: 요청 {len(fake_api.requests)}번"
    )


@pytest.mark.usefixtures("online")
def test_generator_refetches_after_cache_ttl_expires(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """얻은 메이저는 24시간 동안 다시 묻지 않고 쓴다. 24시간이 지나면 기억해 둔 값도 파일 캐시도 버리고 API에 다시 묻는다."""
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
    # 방금 다시 받아 쓴 파일 캐시는 새것이라, 새 인스턴스는 묻지 않는다.
    _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")
    counts.append(len(fake_api.requests))

    assert counts == [1, 1, 2, 2], (
        f"요청 수가 처음 1, 24시간 안에는 그대로 1, 24시간이 지난 뒤 2, 그 뒤 새 인스턴스에서도 2가 아님: {counts}"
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
    """현재 메이저 없이 가릴 수 있는 잘못된 인자는 API에 묻기 전에 거부한다. API가 늦어도 그 오류는 바로 나온다.

    가짜 API의 게이트를 닫고 마감을 0으로 둔다. 검사가 조회보다 늦으면 조회 스레드가 떠서 요청이 하나 생긴다.
    게이트를 연 뒤 조회 스레드가 끝나기를 기다려 요청 수를 센다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    fake_api.gate.clear()
    generator = _generator.HeaderGenerator()

    with pytest.raises(_chrome.UAError) as caught:
        call(generator)
    fake_api.gate.set()
    unfinished = join_fetch_threads()

    assert_korean_value_error(caught.value)
    assert not unfinished, f"게이트를 열었는데 조회 스레드가 끝나지 않음: {unfinished}"
    assert not fake_api.requests, f"인자가 잘못됐는데 API에 먼저 물음: 요청 {len(fake_api.requests)}번"


def test_generator_rejects_negative_cache_ttl() -> None:
    """캐시 유효 기간은 0 이상만 받는다. 음수면 만들 때 까닭을 알리며 거부한다. 오프라인이어도 같다."""
    for offline in (False, True):
        with pytest.raises(_chrome.UAError) as caught:
            _generator.HeaderGenerator(offline=offline, cache_ttl=datetime.timedelta(seconds=-1))

        assert_korean_value_error(caught.value)
        assert "cache_ttl" in str(caught.value), f"어느 인자가 잘못됐는지 알리지 않음: {caught.value}"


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
    """캐시 유효 기간은 `timedelta`만, 캐시 디렉터리는 문자열이나 경로만 받는다. 다른 타입이면 만들 때 까닭을 알리며 거부한다."""
    (name,) = arguments
    for offline in (False, True):
        with pytest.raises(_chrome.UAError) as caught:
            _generator.HeaderGenerator(offline=offline, **arguments)

        assert_korean_value_error(caught.value)
        assert name in str(caught.value), f"어느 인자가 잘못됐는지 알리지 않음: {caught.value}"
        assert received in str(caught.value), f"받은 값과 그 타입을 알리지 않음: {caught.value}"


def test_generator_rejects_empty_cache_dir() -> None:
    """캐시 디렉터리로 빈 문자열을 주면 만들 때 거부한다. 그대로 두면 현재 디렉터리가 되어 캐시 파일이 작업 디렉터리에 생긴다.

    상대 경로는 사용자가 준 그대로 현재 디렉터리를 기준으로 받는다. 오프라인이어도 같은 검사를 한다.
    """
    for offline in (False, True):
        with pytest.raises(_chrome.UAError) as caught:
            _generator.HeaderGenerator(offline=offline, cache_dir="")

        assert_korean_value_error(caught.value)
        assert "cache_dir" in str(caught.value), f"어느 인자가 잘못됐는지 알리지 않음: {caught.value}"


@pytest.mark.usefixtures("online")
def test_r012_generator_first_call_does_not_wait_for_slow_api(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R-012: API가 늦게 답해도 호출은 마감까지만 기다리고 일정 추정으로 돌아온다. 조회는 뒤에서 계속한다.

    가짜 API는 게이트가 닫혀 있어 답하지 않는다. 마감을 0으로 두어 시간을 재지 않고 본다.
    추정값이 돌아온 때에 조회 스레드가 아직 살아 있으면, 호출이 조회가 끝나기를 기다리지 않은 것이다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    fake_api.gate.clear()
    caplog.set_level(logging.DEBUG, logger="macwinua")

    user_agent = _generator.HeaderGenerator().user_agent("mac")
    still_fetching = [thread for thread in threading.enumerate() if thread.name == FETCH_THREAD_NAME and thread.is_alive()]

    assert user_agent == MAC_USER_AGENT_157, f"API가 답하지 않을 때 2026-11-20의 일정 추정 157이 아님: {user_agent}"
    assert still_fetching, "호출이 돌아온 때에 뒤에서 도는 조회 스레드가 없음"
    explained = [message for message in caplog.messages if "마감" in message and HANGUL.search(message)]
    assert explained, f"마감을 넘겨 추정을 쓴다는 것을 로그로 남기지 않음: {caplog.messages}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"WARNING 이상의 로그가 있음: {loud}"


@pytest.mark.usefixtures("online")
def test_generator_does_not_keep_process_alive_for_hung_api(tmp_path: pathlib.Path) -> None:
    """R-077: API가 요청을 받고 답하지 않아도, 온라인 호출을 한 프로세스는 뒤에서 도는 조회를 기다리지 않고 끝난다.

    조회가 끝나지 않는 일은 프로세스 종료 때에야 드러나므로 새 프로세스에서 본다. 상한을 넘기면 실패로 본다.
    """
    result = run_probe(HUNG_API_PROBE, str(tmp_path), stuck="답하지 않는 API에 물은 프로세스. 조회 스레드가 종료를 막음")

    assert result.returncode == 0, f"탐침이 실패로 끝남(종료 코드 {result.returncode}):\n{result.stdout}{result.stderr}"
    printed = result.stdout.splitlines()
    assert len(printed) == 2 and printed[0].startswith("Mozilla/5.0 (Macintosh;"), f"호출이 mac UA를 내지 않음: {printed}"
    assert printed[1] == "GET", f"조회가 답하지 않는 API에 요청을 보내지 않아 매달린 조회를 만들지 못함: {printed}"


@pytest.mark.usefixtures("online")
def test_generator_concurrent_calls_share_one_fetch(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """여러 스레드가 한 생성기를 함께 불러도 API 조회는 한 번만 돈다. 나머지 호출은 그 조회가 끝나기를 기다려 같은 값을 쓴다.

    스레드 여덟 개를 한꺼번에 출발시키고, 조회 하나가 가짜 API에 닿아 게이트에 막힌 뒤에 게이트를 연다.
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

    assert reached_api, "어느 호출의 조회도 가짜 API에 닿지 않음"
    assert not any(caller.is_alive() for caller in callers), "게이트를 열었는데 돌아오지 않은 호출이 있음"
    assert len(fetches) == 1, f"동시에 온 호출 여덟 개가 조회 하나를 나눠 쓰지 않음: 조회 {len(fetches)}번"
    assert user_agents == [MAC_USER_AGENT_158] * 8, f"모든 호출이 API의 다수 메이저 158을 얻지 않음: {user_agents}"


@pytest.mark.usefixtures("online")
def test_r011_r027_instances_do_not_block_each_other(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-011, R-027: 한 인스턴스의 호출이 API를 기다리는 동안에도 다른 인스턴스의 호출은 막히지 않고 답을 얻는다.

    가짜 API는 첫 요청만 게이트로 막고 그다음 요청에는 바로 답한다. 마감이 길어 첫 인스턴스의 호출은 게이트에 묶여 있다.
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

    assert first_request_arrived, "첫 인스턴스의 요청이 가짜 API에 닿지 않음"
    assert answered_while_other_waits == {"free": MAC_USER_AGENT_158}, (
        f"다른 인스턴스가 API를 기다리는 동안 둘째 인스턴스가 API 값 158을 얻지 못함: {answered_while_other_waits}"
    )
    assert other_still_waiting, "둘째 인스턴스가 답을 얻은 때에 첫 인스턴스의 호출이 이미 끝나 있어, 막힘을 보지 못함"
    assert user_agents.get("waiting") == MAC_USER_AGENT_158, f"게이트를 연 뒤 첫 인스턴스가 158을 얻지 못함: {user_agents}"


@pytest.mark.usefixtures("online")
def test_generator_uses_late_fetch_result_without_new_request(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """마감을 넘겨 추정값을 낸 뒤에 조회가 끝나면, 다음 호출은 API에 다시 묻지 않고 늦게 온 그 값을 쓴다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 0)
    fake_api.gate.clear()
    generator = _generator.HeaderGenerator()

    before_answer = generator.user_agent("mac")
    fake_api.gate.set()
    unfinished = join_fetch_threads()
    after_answer = generator.user_agent("mac")

    assert before_answer == MAC_USER_AGENT_157, f"API가 답하기 전의 호출이 일정 추정 157을 내지 않음: {before_answer}"
    assert not unfinished, f"게이트를 열었는데 조회 스레드가 끝나지 않음: {unfinished}"
    assert after_answer == MAC_USER_AGENT_158, f"늦게 온 API 값 158을 다음 호출이 쓰지 않음: {after_answer}"
    assert len(fake_api.requests) == 1, f"늦게 온 값을 두고 API에 다시 물음: 요청 {len(fake_api.requests)}번"


@pytest.mark.usefixtures("online")
def test_generator_does_not_wait_again_while_overdue_fetch_is_running(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """마감을 넘긴 조회가 아직 도는 동안 오는 호출은 그 조회를 다시 기다리지 않고 바로 일정 추정을 낸다.

    첫 호출은 마감 0으로 조회를 띄우고 돌아온다. 그 뒤 마감을 길게 늘려, 다음 호출이 조회를 기다리면 게이트에 묶이게 한다.
    게이트를 연 뒤에는 늦게 온 값을 그대로 쓴다.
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

    assert first == MAC_USER_AGENT_157, f"게이트에 막힌 조회가 마감 0에 답을 냄: {first}"
    assert fetch_in_progress, "첫 호출의 조회가 가짜 API에 닿지 않아 조회 중인 상태를 만들지 못함"
    assert answered_while_fetching == [MAC_USER_AGENT_157], (
        f"마감을 넘긴 조회가 도는 동안 다음 호출이 바로 일정 추정 157을 내지 않고 다시 기다림: {answered_while_fetching}"
    )
    assert not unfinished, f"게이트를 열었는데 조회 스레드가 끝나지 않음: {unfinished}"
    assert after_answer == MAC_USER_AGENT_158, f"늦게 온 API 값 158을 그 뒤의 호출이 쓰지 않음: {after_answer}"
    assert len(fake_api.requests) == 1, f"조회 하나 말고도 API에 요청이 감: {len(fake_api.requests)}번"


@pytest.mark.usefixtures("online")
def test_generator_suppresses_retry_for_ten_minutes(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """조회가 실패하면 그 뒤 10분 동안은 API에 다시 묻지 않고 일정 추정을 쓴다. 10분이 지나면 다시 묻는다.

    유효 기간이 0이라 호출마다 묻게 되어 있어도 실패 뒤의 이 억제가 앞선다. 네트워크가 없는 곳에서 호출마다 기다리지 않는다.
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
        assert not unfinished, f"조회 스레드가 끝나지 않음: {unfinished}"
        counts.append(len(fake_api.requests))

    assert user_agents == [MAC_USER_AGENT_157] * 3, f"API가 실패하는 동안 일정 추정 157을 내지 않음: {user_agents}"
    assert counts == [1, 1, 2], f"요청 수가 실패한 때 1, 9분 59초 뒤에도 1, 10분 뒤에 2가 아님: {counts}"


@pytest.mark.usefixtures("online")
def test_generator_new_instances_do_not_fetch_again_while_overdue_fetch_is_running(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-079: 마감을 넘긴 조회가 도는 동안, 같은 캐시 파일을 쓰는 새 인스턴스는 기다리지 않고 조회도 더 띄우지 않는다.

    끝나지 않는 이름 조회 앞에서, 인스턴스를 짧게 쓰고 버리는 프로그램이 호출마다 마감까지 기다리고 스레드를 쌓지 않게 한다.
    첫 인스턴스는 마감 0으로 조회를 띄우고 돌아온다. 그 뒤 마감을 길게 늘려, 어느 호출이든 조회를 기다리면 게이트에 묶이게 한다.
    첫 인스턴스를 다시 불러도 바로 돌아온다. 게이트를 열어 그 조회가 성공하면 억제가 풀려, 다음 새 인스턴스는 API의 값을 쓴다.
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

    assert first_answer == MAC_USER_AGENT_157, f"게이트에 막힌 조회가 마감 0에 답을 냄: {first_answer}"
    assert fetch_waiting, "첫 인스턴스의 조회가 가짜 API에 닿지 않아 마감을 넘긴 조회를 만들지 못함"
    assert answered_while_fetching == [MAC_USER_AGENT_157] * 4, (
        f"마감을 넘긴 조회가 도는 동안 새 인스턴스 셋과 첫 인스턴스가 바로 추정 157을 내지 않고 기다림: {answered_while_fetching}"
    )
    assert len(fetch_threads) == 1, f"마감을 넘긴 조회가 도는 동안 조회 스레드가 하나가 아님: {len(fetch_threads)}개"
    assert not unfinished, f"게이트를 열었는데 조회 스레드가 끝나지 않음: {unfinished}"
    assert after_success == MAC_USER_AGENT_158, (
        f"늦게 성공한 조회 뒤에도 억제가 남아 새 인스턴스가 API의 158을 쓰지 않음: {after_success}"
    )
    assert len(fake_api.requests) == 1, f"조회 하나 말고도 API에 요청이 감: {len(fake_api.requests)}번"


@pytest.mark.usefixtures("online")
def test_generator_success_right_after_deadline_leaves_no_suppression(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-082: 마감을 넘긴 바로 그때 조회가 성공해도, 같은 캐시 파일을 쓰는 새 인스턴스는 억제에 막히지 않고 API의 값을 쓴다.

    기다리던 호출이 시간 초과로 깬 뒤 락을 다시 잡기 전에 조회가 성공해 억제를 푸는 경우다.
    조회가 끝나기를 실제로 기다린 다음에 시간 초과를 알리는 완료 표시를 끼워, 그 순서를 결정적으로 만든다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))

    class DoneAfterDeadline(threading.Event):
        """조회가 끝나기를 기다린 뒤에도 마감 안에 끝나지 않은 것처럼 거짓을 돌려준다."""

        def wait(self, timeout: float | None = None) -> bool:
            super().wait(JOIN_TIMEOUT_SECONDS)
            return False

    real_fetch = _adapters._Fetch
    monkeypatch.setattr(_adapters, "_Fetch", lambda cache_file: real_fetch(cache_file, done=DoneAfterDeadline()))
    timed_out = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")
    monkeypatch.setattr(_adapters, "_Fetch", real_fetch)
    unfinished = join_fetch_threads()

    after_success = _generator.HeaderGenerator(cache_dir=tmp_path).user_agent("mac")

    assert timed_out == MAC_USER_AGENT_157, f"시간 초과를 알린 호출이 일정 추정 157을 내지 않음: {timed_out}"
    assert not unfinished, f"조회 스레드가 끝나지 않음: {unfinished}"
    assert after_success == MAC_USER_AGENT_158, (
        f"마감 직후에 성공한 조회 뒤에도 억제가 남아 새 인스턴스가 API의 158을 쓰지 않음: {after_success}"
    )


@pytest.mark.usefixtures("online")
def test_generator_call_again_while_fetch_thread_starts_does_not_wait(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-083, R-085: 조회 스레드를 띄우는 사이에 같은 스레드에서 다시 들어온 호출은 조회를 더 띄우지도, 그 조회를 기다리지도 않고
    바로 일정 추정을 낸다.

    스레드가 시작하기를 기다리는 동안 온 시그널의 처리기가 같은 생성기를 부르는 경우다.
    띄우는 함수를 바꿔 끼워 그 순간에 다시 부른다. 바깥 호출이 락을 쥐고 있어 그 조회는 끝나지 못하므로,
    다시 들어온 호출이 기다리면 마감을 헛되이 넘기고 조회를 마감 넘김으로 적는다.
    마감은 라이브러리의 2초로 두고, 바깥 호출은 그 조회를 기다려 API의 값을 얻는지 본다.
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
        f"스레드를 띄우는 사이에 다시 들어온 호출이 추정 157을 내지 않음: {answers_again}"
    )
    assert outer == MAC_USER_AGENT_158, (
        f"다시 들어온 호출이 끝날 수 없는 조회를 기다려 마감 넘김으로 적어, 바깥 호출이 API의 158을 얻지 못함: {outer}"
    )
    assert len(fake_api.requests) == 1, f"조회 하나 말고도 API에 요청이 감: {len(fake_api.requests)}번"


@pytest.mark.usefixtures("online")
def test_generator_call_again_while_fetch_is_prepared_does_not_start_another(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-086: 조회를 진행 중으로 적기 전에 같은 스레드에서 다시 들어온 호출은 조회를 따로 띄우지 않고 바로 일정 추정을 낸다.

    조회 기록을 만드는 사이에 온 시그널의 처리기가 같은 생성기를 부르는 경우다.
    조회 기록을 만드는 함수를 바꿔 끼워 그 순간에 다시 부른다.
    마감은 라이브러리의 2초로 두고, 바깥 호출은 자기 조회 하나를 기다려 API의 값을 얻는지 본다.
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
        f"조회 기록을 만드는 사이에 다시 들어온 호출이 추정 157을 내지 않음: {answers_again}"
    )
    assert not unfinished, f"조회 스레드가 끝나지 않음: {unfinished}"
    assert len(fake_api.requests) == 1, f"다시 들어온 호출이 조회를 따로 띄움: 요청 {len(fake_api.requests)}번"
    assert outer == MAC_USER_AGENT_158, f"바깥 호출이 API의 158을 얻지 못함: {outer}"


@pytest.mark.usefixtures("online")
def test_generator_overdue_fetch_suppresses_even_with_expired_retry_entry(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """R-084: 앞선 실패가 남긴 억제 항목이 이미 지났어도, 마감을 넘긴 조회는 억제를 걸어 새 인스턴스가 조회를 더 띄우지 않는다.

    실패 뒤 10분이 지나 다시 띄운 조회가 답하지 않는 API에 묶인 경우다. 시계를 멈추고, 같은 캐시 열쇠에
    다시 물어도 되는 시각이 바로 지금인 억제 항목을 넣어 둔다. 첫 인스턴스는 마감 0으로 조회를 띄우고 돌아온다.
    그 뒤 마감을 길게 늘려, 새 인스턴스가 조회를 띄우고 기다리면 게이트에 묶이게 한다.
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

    assert first_answer == MAC_USER_AGENT_157, f"게이트에 막힌 조회가 마감 0에 답을 냄: {first_answer}"
    assert fetch_waiting, "첫 인스턴스의 조회가 가짜 API에 닿지 않아 마감을 넘긴 조회를 만들지 못함"
    assert not unfinished, f"게이트를 열었는데 조회 스레드가 끝나지 않음: {unfinished}"
    assert len(fake_api.requests) == 1, (
        f"지난 억제 항목 앞에서 마감을 넘긴 조회가 억제를 걸지 않아 새 인스턴스가 조회를 더 띄움: 요청 {len(fake_api.requests)}번"
    )
    assert answered_while_fetching == [MAC_USER_AGENT_157], (
        f"마감을 넘긴 조회가 도는 동안 새 인스턴스가 바로 추정 157을 내지 않고 기다림: {answered_while_fetching}"
    )


@pytest.mark.usefixtures("online")
def test_generator_retry_suppression_is_shared_by_instances_using_same_cache(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """조회가 실패하면 같은 캐시 파일을 쓰는 다른 인스턴스도 10분 동안은 API에 다시 묻지 않는다.

    다른 캐시 디렉터리를 쓰는 인스턴스는 따로 묻는다. 파일 캐시 없이 도는 인스턴스끼리도 억제를 함께 쓴다.
    인스턴스를 짧게 쓰고 버리는 프로그램이 네트워크가 없는 곳에서 인스턴스마다 다시 묻지 않게 한다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    clock = [CACHE_NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    fake_api.responses = [CannedResponse(b'{"error": {"code": 500, "status": "INTERNAL"}}', status=500)]
    counts: list[int] = []

    def call_new_instance(**arguments: Any) -> None:
        _generator.HeaderGenerator(**arguments).user_agent("mac")
        unfinished = join_fetch_threads()
        assert not unfinished, f"조회 스레드가 끝나지 않음: {unfinished}"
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
        "요청 수가 실패 1, 같은 캐시의 새 인스턴스 그대로 1, 다른 캐시 2, 파일 캐시 없는 인스턴스 3, 또 하나 그대로 3, "
        f"10분 뒤 4가 아님: {counts}"
    )


@pytest.mark.usefixtures("online")
def test_generator_success_clears_retry_suppression_of_same_cache(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """같은 캐시 파일을 쓰는 인스턴스의 조회가 성공하면, 앞서 다른 인스턴스의 실패로 걸린 억제를 지운다.

    첫 인스턴스의 조회는 게이트에 막혀 있고, 그동안 둘째 인스턴스의 조회가 실패해 억제가 걸린다.
    게이트를 열어 첫 조회가 성공한 뒤에는, 유효 기간이 0인 셋째 인스턴스가 10분을 기다리지 않고 다시 묻는다.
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
    # 마감을 넘긴 그 조회가 건 실패 억제를 지운다. 아래 호출이 억제에 막히지 않고 새 조회를 띄우는 경우를 본다.
    monkeypatch.setattr(_adapters, "_RETRY_AT", {})
    while_failed = _generator.HeaderGenerator(**arguments).user_agent("mac")
    fake_api.gate.set()
    unfinished = join_fetch_threads()

    after_success = _generator.HeaderGenerator(**arguments).user_agent("mac")

    assert first_fetch_waiting, "첫 인스턴스의 조회가 가짜 API에 닿지 않아 막힌 상태를 만들지 못함"
    assert while_failed == MAC_USER_AGENT_157, f"둘째 인스턴스의 조회가 실패했는데 일정 추정 157이 아님: {while_failed}"
    assert not unfinished, f"게이트를 열었는데 조회 스레드가 끝나지 않음: {unfinished}"
    assert after_success == MAC_USER_AGENT_158, f"성공한 조회 뒤에도 억제가 남아 API의 158을 얻지 못함: {after_success}"
    assert len(fake_api.requests) == 3, f"성공한 조회 뒤 셋째 인스턴스가 API에 묻지 않음: 요청 {len(fake_api.requests)}번"


@pytest.mark.usefixtures("online")
def test_generator_zero_ttl_refetches_on_success(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """유효 기간이 0이면 조회가 성공하고 있어도 부를 때마다 API에 다시 묻는다. 방금 기억한 값도 방금 쓴 파일 캐시도 쓰지 않는다.

    시계를 멈춰 두어, 얻은 바로 그 순간에도 유효 기간 0은 이미 지난 것으로 치는지 본다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_now", lambda: CACHE_NOW)
    generator = _generator.HeaderGenerator(cache_dir=tmp_path, cache_ttl=datetime.timedelta(0))

    user_agents = [generator.user_agent("mac") for _ in range(3)]

    assert user_agents == [MAC_USER_AGENT_158] * 3, f"호출마다 API의 다수 메이저 158을 내지 않음: {user_agents}"
    assert len(fake_api.requests) == 3, f"유효 기간이 0인데 호출 세 번에 요청이 세 번이 아님: {len(fake_api.requests)}번"


@pytest.mark.usefixtures("online")
def test_generator_recovers_after_interrupt_while_fetch_thread_starts(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-089: 조회 스레드를 띄우는 도중 `KeyboardInterrupt`가 나도 띄우지 못한 조회를 진행 중으로 남기지 않는다.

    남기면 그 인스턴스의 다음 호출들은 끝나지 않을 조회를 마감까지 기다린다. 마감을 길게 둔 채 호출을 시험의 스레드에서
    돌려, 호출이 무언가를 기다리면 상한 있는 join에서 드러나게 한다.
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

    assert not calls.is_alive(), f"띄우지 못한 조회를 기다리느라 다음 호출이 {JOIN_TIMEOUT_SECONDS}초 안에 돌아오지 않음"
    assert user_agents == [MAC_USER_AGENT_158], f"다음 호출이 새로 조회해 API 값 158을 내지 않음: {user_agents}"


@pytest.mark.usefixtures("online")
def test_generator_falls_back_when_thread_cannot_start(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """조회 스레드를 띄울 수 없어도 예외를 내지 않고 일정 추정을 쓴다. 스레드를 더 만들 수 없는 프로세스에서도 헤더는 나온다.

    띄우지 못한 조회를 기다릴 것으로 남겨 두지 않으므로, 둘째 호출도 마감까지 기다리지 않고 바로 돌아온다.
    마감은 길게 둔 채 호출을 시험의 스레드에서 돌려, 호출이 무언가를 기다리면 상한 있는 join에서 드러나게 한다.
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

    assert not calls.is_alive(), f"스레드를 띄우지 못한 뒤의 호출이 {JOIN_TIMEOUT_SECONDS}초 안에 돌아오지 않음"
    assert user_agents == [MAC_USER_AGENT_157] * 2, f"스레드를 띄울 수 없을 때 일정 추정 157을 내지 않음: {user_agents}"
    assert not fake_api.requests, f"조회 스레드가 없는데 API에 요청이 감: {len(fake_api.requests)}번"
    assert caplog.records, "스레드를 띄우지 못한 까닭을 로그로 남기지 않음"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"WARNING 이상의 로그가 있음: {loud}"
    not_korean = [record.getMessage() for record in caplog.records if not HANGUL.search(record.getMessage())]
    assert not not_korean, f"한글이 없는 로그 메시지가 있음: {not_korean}"


@pytest.mark.usefixtures("online")
def test_generator_does_not_deadlock_when_log_handler_calls_again() -> None:
    """R-078: 라이브러리의 DEBUG 로그를 받은 사용자 처리기가 같은 `ua`를 다시 불러도 멈추지 않는다.

    조회 스레드를 띄우지 못한 까닭을 남기는 로그 길을 탄다. 처리기는 같은 스레드와 다른 스레드에서 한 번씩 부른다.
    멈추면 풀리지 않으므로 새 프로세스에서 보고, 상한을 넘기면 실패로 본다.
    """
    result = run_probe(LOG_REENTRY_PROBE, stuck="로그 처리기가 같은 ua를 다시 부른 프로세스. 조회 락에서 멈춤")

    assert result.returncode == 0, f"탐침이 실패로 끝남(종료 코드 {result.returncode}):\n{result.stdout}{result.stderr}"
    printed = [line.split(")")[0] for line in result.stdout.splitlines()]
    expected = ["Mozilla/5.0 (Windows NT 10.0; Win64; x64", "Mozilla/5.0 (Windows NT 10.0; Win64; x64"]
    assert printed == [*expected, "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7"], (
        f"처리기의 두 호출과 처음 호출이 차례로 win, win, mac UA를 내지 않음: {result.stdout!r}"
    )


@pytest.mark.skipif(sys.platform == "win32", reason="Windows에는 SIGALRM과 setitimer가 없음")
@pytest.mark.usefixtures("online")
def test_generator_log_handler_in_fetch_thread_does_not_delay_first_answer(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R-091: 조회 스레드가 남긴 DEBUG 로그를 받은 처리기가 같은 생성기를 불러도, 첫 호출은 API의 값을 얻는다.

    처리기가 부른 호출은 조회 스레드 안에서 돈다. 그 호출이 그 조회 자신을 기다리면 조회가 마감을 넘기고,
    첫 호출은 마감 뒤에 일정 추정으로 돌아간다. 처리기가 부른 호출은 기다리지 않고 바로 답해야 한다.
    마감은 라이브러리의 2초로 둔다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 2.0)
    generator = _generator.HeaderGenerator()
    calls_again = [generator]
    answers_in_fetch_thread: list[str] = []

    class CallAgainFromFetchThread(logging.Handler):
        """조회 스레드에서 받은 첫 로그에서만 같은 생성기를 다시 부른다."""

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
        f"조회 스레드의 처리기가 부른 호출이 기다리지 않고 일정 추정 157을 내지 않음: {answers_in_fetch_thread}"
    )
    assert first == MAC_USER_AGENT_158, f"처리기가 부른 호출이 조회를 붙잡아 첫 호출이 API의 158을 얻지 못함: {first}"
    assert len(fake_api.requests) == 1, f"조회 하나 말고도 API에 요청이 감: {len(fake_api.requests)}번"


@pytest.mark.usefixtures("online")
def test_generator_does_not_deadlock_when_signal_handler_calls_again(tmp_path: pathlib.Path) -> None:
    """R-078: 주 스레드의 호출이 도는 사이에 온 시그널의 처리기가 같은 생성기를 다시 불러도 멈추지 않는다.

    네트워크가 없는 곳처럼 첫 조회가 실패해 억제 중인 생성기를 되풀이해 부르며, 0.5밀리초마다 시그널을 보낸다.
    멈추면 풀리지 않으므로 새 프로세스에서 보고, 상한을 넘기면 실패로 본다.
    """
    result = run_probe(
        SIGNAL_REENTRY_PROBE, str(tmp_path), stuck="시그널 처리기가 같은 생성기를 다시 부른 프로세스. 조회 락에서 멈춤"
    )

    assert result.returncode == 0, f"탐침이 실패로 끝남(종료 코드 {result.returncode}):\n{result.stdout}{result.stderr}"
    handled = int(result.stdout.split()[1])
    assert handled > 0, f"시그널 처리기가 생성기를 부르지 않아 다시 들어오는 길을 만들지 못함: {result.stdout!r}"


@pytest.mark.usefixtures("online")
def test_generator_recovers_when_fetch_thread_raises_unexpected_error(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """조회 스레드에서 예상하지 못한 오류가 나도 호출은 일정 추정으로 돌아오고, 그 조회가 다음 호출을 붙잡아 두지 않는다.

    연결이 네트워크 오류가 아닌 `RuntimeError`를 한 번 낸다. 억제 시간 10분이 지난 뒤의 호출은 새로 물어 API 값을 얻는다.
    스레드 밖으로 나간 오류는 stderr에 찍히므로, 그런 오류가 없어야 하고 로그도 DEBUG뿐이어야 한다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    clock = [CACHE_NOW]
    monkeypatch.setattr(_adapters, "_now", lambda: clock[0])
    caplog.set_level(logging.DEBUG, logger="macwinua")
    real_open = urllib.request.OpenerDirector.open
    raised: list[str] = []

    def open_failing_once(self: urllib.request.OpenerDirector, *args: Any, **kwargs: Any) -> Any:
        if not raised:
            raised.append("연결하다 예상하지 못한 오류가 남")
            raise RuntimeError(raised[0])
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", open_failing_once)
    generator = _generator.HeaderGenerator()

    during_error = generator.user_agent("mac")
    unfinished = join_fetch_threads()
    clock[0] = CACHE_NOW + datetime.timedelta(minutes=10)
    after_error = generator.user_agent("mac")

    assert raised, "연결이 오류를 내는 경로를 지나지 않음"
    assert during_error == MAC_USER_AGENT_157, f"조회 스레드에서 오류가 났을 때 일정 추정 157을 내지 않음: {during_error}"
    assert not unfinished, f"오류가 난 조회 스레드가 끝나지 않음: {unfinished}"
    assert after_error == MAC_USER_AGENT_158, f"오류가 지나간 뒤의 호출이 새로 물어 API 값 158을 얻지 못함: {after_error}"
    loud = [f"{record.levelname}: {record.getMessage()}" for record in caplog.records if record.levelno >= logging.WARNING]
    assert not loud, f"WARNING 이상의 로그가 있음: {loud}"


@pytest.mark.skipif(sys.platform != "linux", reason="스레드가 도는 프로세스의 fork는 리눅스에서만 탈 없이 시험할 수 있음")
@pytest.mark.filterwarnings("ignore:.*use of fork:DeprecationWarning")
@pytest.mark.usefixtures("online")
def test_generator_survives_fork_during_fetch(fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """R-081: 조회가 뒤에서 도는 동안 fork된 자식에서도 생성기는 멈추지 않고 답을 낸다.

    부모의 조회는 게이트에 막혀 마감을 넘겼다. 자식에는 그 조회 스레드가 없으므로, 자식의 호출은 그 조회가 건 억제에
    막히지 않고 새 조회를 띄워야 답을 얻는다.
    가짜 API는 첫 요청만 막고 그다음 요청에는 바로 답한다. 자식은 얻은 값이 API의 158이면 0으로 끝난다.
    macOS에서는 스레드가 도는 프로세스를 fork하면 자식이 시스템 라이브러리 안에서 죽을 수 있어 리눅스에서만 돌린다.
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
        # 자식은 어떤 경우에도 시험 실행기로 돌아가지 않고 여기서 끝낸다.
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

    assert before_fork == MAC_USER_AGENT_157, f"게이트에 막힌 조회가 마감 0에 답을 냄: {before_fork}"
    assert fetch_in_progress, "부모의 조회가 가짜 API에 닿지 않아 조회 중에 fork하지 못함"
    assert status is not None, "자식이 30초 안에 끝나지 않아 강제로 끝냄. 자식의 호출이 멈춘 것임"
    assert os.waitstatus_to_exitcode(status) == 0, (
        f"자식에서 생성기가 API의 158을 내지 못함: 종료 코드 {os.waitstatus_to_exitcode(status)}"
    )


@pytest.mark.usefixtures("online")
def test_generator_offline_env_makes_no_request(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, isolated_home: pathlib.Path
) -> None:
    """환경 변수 `MACWINUA_OFFLINE`을 켜면 API에 묻지 않고 캐시 파일도 만들지 않으며, 내장 일정과 날짜만으로 메이저를 정한다.

    변수는 부를 때마다 읽는다. 인스턴스를 만든 뒤에 켜도 먹고, 끄면 다시 API에 묻는다.
    다시 켜면 그사이 API에서 얻어 기억하고 캐시에 적어 둔 158이 있어도 쓰지 않고 일정 추정 157을 낸다.
    반대로 변수를 켠 채 만든 인스턴스도, 부를 때 꺼져 있으면 API에 묻는다.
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

    assert offline == MAC_USER_AGENT_157, f"오프라인 변수를 켰을 때 2026-11-20의 일정 추정 157이 아님: {offline}"
    assert requests_while_offline == 0, f"오프라인 변수를 켰는데 API에 요청이 감: {requests_while_offline}번"
    assert not files_while_offline, f"오프라인 변수를 켰는데 캐시 파일이나 디렉터리가 생김: {files_while_offline}"
    assert online_again == MAC_USER_AGENT_158, f"변수를 끈 뒤에 API의 다수 메이저 158을 쓰지 않음: {online_again}"
    assert offline_again == MAC_USER_AGENT_157, f"변수를 다시 켰는데 기억해 둔 API 값을 씀: {offline_again}"
    assert requests_before_made_offline == 1, f"변수를 끈 동안의 한 번 말고도 API에 요청이 감: {requests_before_made_offline}번"
    assert online_after_made_offline == MAC_USER_AGENT_158, (
        f"변수를 켠 채 만든 인스턴스가 꺼진 뒤 부를 때 API의 158을 쓰지 않음: {online_after_made_offline}"
    )
    assert len(fake_api.requests) == 2, f"변수를 켠 채 만든 인스턴스가 꺼진 뒤 API에 한 번 묻지 않음: {len(fake_api.requests)}번"


def test_generator_uses_current_date_at_each_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """만들어 둔 생성기도 부를 때마다 그날 날짜로 메이저를 정한다. 오래 도는 프로세스에서도 메이저가 따라 오른다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 20))
    generator = _generator.HeaderGenerator(offline=True)

    before = generator.user_agent("mac")
    monkeypatch.setattr(_generator, "_today", lambda: datetime.date(2026, 11, 24))
    after = generator.user_agent("mac")

    assert "Chrome/157.0.0.0" in before, f"2026-11-20의 메이저가 다름(기대 157): {before}"
    assert "Chrome/158.0.0.0" in after, f"날짜가 2026-11-24로 바뀐 뒤의 메이저가 다름(기대 158): {after}"


def test_generator_rejects_version_outside_three_majors(monkeypatch: pytest.MonkeyPatch) -> None:
    """버전은 현재 메이저와 그 아래 둘만 받는다. 2026-11-29에는 158, 157, 156이고, 그 밖은 쓸 수 있는 값을 알리며 거부한다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    for version in (156, 157, 158):
        expected = MAC_USER_AGENT_158.replace("Chrome/158.0.0.0", f"Chrome/{version}.0.0.0")
        assert generator.user_agent("mac", version=version) == expected, f"허용 범위 안의 {version}을 쓰지 않음"
    for version in (155, 159):
        for call in (generator.user_agent, generator.get_headers):
            with pytest.raises(_chrome.UAError) as caught:
                call("mac", version=version)
            assert_korean_value_error(caught.value)
            message = str(caught.value)
            assert all(allowed in message for allowed in ("156", "157", "158")), f"쓸 수 있는 값을 알리지 않음: {message}"


@pytest.mark.parametrize(
    ("version", "received"),
    [
        pytest.param("158", "'158' (str)", id="str"),
        pytest.param(158.0, "158.0 (float)", id="float"),
        pytest.param(True, "True (bool)", id="bool"),
    ],
)
def test_generator_rejects_non_int_version(version: Any, received: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """버전은 정수만 받는다. 숫자로 읽히는 문자열, 값이 같은 실수, 불 값도 정수여야 한다고 알리며 거부한다.

    메시지에는 받은 값과 그 타입 이름을 함께 적는다. `158`과 `'158'`처럼 눈으로 헷갈리는 값을 가려 주려는 것이다.
    """
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    for call in (generator.user_agent, generator.get_headers):
        with pytest.raises(_chrome.UAError) as caught:
            call("mac", version=version)
        assert_korean_value_error(caught.value)
        assert "정수" in str(caught.value), f"정수여야 한다고 알리지 않음: {caught.value}"
        assert received in str(caught.value), f"받은 값과 타입 이름 {received}를 알리지 않음: {caught.value}"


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
    """플랫폼은 `mac`과 `win`만 받는다. 그 밖의 값은 받는 값을 알리며 거부한다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    for call in (generator.user_agent, generator.get_headers):
        with pytest.raises(_chrome.UAError) as caught:
            call(platform)
        assert_korean_value_error(caught.value)
        message = str(caught.value)
        assert "mac" in message and "win" in message, f"받는 값을 알리지 않음: {message}"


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
    """R-007: 공개 메서드는 `*args`와 `**kwargs` 없이 이름 있는 매개변수만 받는다. 이름, 종류, 기본값이 1.0 계약과 같다.

    생성자의 설정은 모두 키워드로만 받는다.
    """
    parameters = inspect.signature(getattr(_generator.HeaderGenerator, method)).parameters.values()

    actual = [(parameter.name, parameter.kind, parameter.default) for parameter in parameters]
    assert actual == contract, f"{method}의 매개변수가 계약과 다름: {actual}"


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
    """플랫폼을 주지 않으면 mac과 win 가운데 하나를 골라 그 플랫폼의 값을 낸다. 고르는 함수를 바꿔 끼워 두 경우를 다 본다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    offered: list[list[str]] = []

    def choose(candidates: Sequence[_chrome.Platform]) -> _chrome.Platform:
        offered.append(sorted(candidates))
        return chosen

    monkeypatch.setattr(_generator, "_choose_platform", choose)
    generator = _generator.HeaderGenerator(offline=True)

    lone_user_agent = generator.user_agent()
    headers = generator.get_headers()

    assert offered == [["mac", "win"], ["mac", "win"]], f"호출마다 mac과 win을 후보로 주지 않음: {offered}"
    assert lone_user_agent == user_agent, f"고른 플랫폼 {chosen}의 UA가 아님: {lone_user_agent}"
    assert headers["User-Agent"] == user_agent, f"헤더의 UA가 고른 플랫폼 {chosen}의 것이 아님: {headers['User-Agent']}"
    assert headers["sec-ch-ua-platform"] == platform_name, (
        f"헤더의 플랫폼 이름이 고른 플랫폼 {chosen}의 것이 아님: {headers['sec-ch-ua-platform']}"
    )


def test_generator_default_chooser_picks_known_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """고르는 함수를 바꿔 끼우지 않아도 플랫폼 없는 호출은 mac이나 win의 값만 낸다. 기본으로 쓰는 고르기를 실제로 부른다."""
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))
    generator = _generator.HeaderGenerator(offline=True)

    user_agents = {generator.user_agent() for _ in range(20)}

    assert user_agents <= {MAC_USER_AGENT_158, WIN_USER_AGENT_158}, (
        f"기본 고르기로 얻은 UA 가운데 mac이나 win의 것이 아닌 값이 있음: {sorted(user_agents)}"
    )


def test_today_is_utc_date(monkeypatch: pytest.MonkeyPatch) -> None:
    """오늘 날짜는 컴퓨터의 지역 날짜가 아니라 UTC 날짜다. 한국의 새벽은 UTC로 아직 전날이다."""
    frozen = types.SimpleNamespace(datetime=KoreaClock, date=KoreaCalendar, UTC=datetime.UTC)
    monkeypatch.setattr(_generator, "datetime", frozen)

    today = _generator._today()

    assert today == datetime.date(2026, 11, 29), f"UTC 날짜 2026-11-29가 아님(지역 날짜는 2026-11-30): {today}"
