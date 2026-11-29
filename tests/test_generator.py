"""HeaderGenerator를 사용자가 부르는 대로 불러 출력이 실제 Chrome과 같은지 확인한다."""

import datetime
import json
import types
from typing import Self

import pytest

from macwinua import _chrome, _generator
from tests.conftest import ROOT
from tools import update_release_data

DASH_FIXTURE = ROOT / "tests" / "data" / "chromiumdash-schedule-2026-11-29.json"
# 이 맥의 Chrome 158이 창을 띄운 채 최상위 탐색에 보낸 헤더다.
HEADED_CAPTURE = ROOT / "tests" / "data" / "chrome-158.0.8127.89-mac-headed-http.json"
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


def pin_schedule_and_date(monkeypatch: pytest.MonkeyPatch, today: datetime.date) -> None:
    """일정과 날짜를 고정한다. 일정은 내장 자료가 아니라 저장소에 둔 Dash 고정 자료다."""
    payload = json.loads(DASH_FIXTURE.read_text(encoding="utf-8"))
    schedule = _chrome.ReleaseSchedule(tuple(update_release_data.extract_schedule(payload)))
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


def test_today_is_utc_date(monkeypatch: pytest.MonkeyPatch) -> None:
    """오늘 날짜는 컴퓨터의 지역 날짜가 아니라 UTC 날짜다. 한국의 새벽은 UTC로 아직 전날이다."""
    frozen = types.SimpleNamespace(datetime=KoreaClock, date=KoreaCalendar, UTC=datetime.UTC)
    monkeypatch.setattr(_generator, "datetime", frozen)

    today = _generator._today()

    assert today == datetime.date(2026, 11, 29), f"UTC 날짜 2026-11-29가 아님(지역 날짜는 2026-11-30): {today}"
