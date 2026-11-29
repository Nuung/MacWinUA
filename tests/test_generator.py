"""HeaderGenerator를 사용자가 부르는 대로 불러 출력이 실제 Chrome과 같은지 확인한다."""

import datetime
import inspect
import json
import types
from collections.abc import Sequence
from typing import Any, Self

import pytest

from macwinua import _chrome, _generator
from tests._support import DASH_FIXTURE, HANGUL, ROOT, FakeVersionHistoryApi
from tools import update_release_data

# 이 맥의 Chrome 158이 창을 띄운 채 최상위 탐색에 보낸 헤더다.
HEADED_CAPTURE = ROOT / "tests" / "data" / "chrome-158.0.8127.89-mac-headed-http.json"
# 같은 Chrome이 Google 호스트로 가는 최상위 탐색에 HTTP/2로 보낸 헤더다. `Priority`는 HTTP/2에서만 나간다.
H2_CAPTURE = ROOT / "tests" / "data" / "chrome-158.0.8127.89-mac-headed-h2.json"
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


def test_r004_r033_generator_headers_match_chrome_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-004, R-033: 헤더의 집합, 순서, 값은 실제 Chrome 158이 최상위 탐색에 보낸 것과 같다.

    집합과 순서와 값은 HTTP/2 캡처와, 이름의 대소문자는 HTTP/1.1 캡처와 견준다.
    두 캡처 모두 `--accept-lang=en-US,en`으로 받아 `Accept-Language`도 그대로 견준다.
    """
    h2_capture = json.loads(H2_CAPTURE.read_text(encoding="utf-8"))["headers"]
    # HTTP/2의 이름은 모두 소문자다. `:`로 시작하는 유사 헤더는 요청 줄에 해당해 뺀다.
    sent_over_h2 = [
        (name, value) for name, value in h2_capture if not name.startswith(":") and name not in GOOGLE_HOST_ONLY_HEADERS
    ]
    http1_capture = json.loads(HEADED_CAPTURE.read_text(encoding="utf-8"))["headers"]
    sent_over_http1 = [(name, value) for name, value in http1_capture if name not in HTTP1_ONLY_HEADERS]
    pin_schedule_and_date(monkeypatch, datetime.date(2026, 11, 29))

    headers = _generator.HeaderGenerator(offline=True).get_headers("mac")

    assert len(sent_over_h2) == 13, f"HTTP/2 캡처에서 견줄 헤더가 13개가 아님: {len(sent_over_h2)}개"
    lowered = [(name.lower(), value) for name, value in headers.items()]
    assert lowered == sent_over_h2, f"헤더의 집합, 순서, 값이 HTTP/2 캡처와 다름: {lowered}"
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
    """R-007: 공개 메서드는 `*args`와 `**kwargs` 없이 이름 있는 매개변수만 받는다. 이름, 종류, 기본값이 1.0 계약과 같다."""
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
