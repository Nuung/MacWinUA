"""HeaderGenerator를 사용자가 부르는 대로 불러 출력이 실제 Chrome과 같은지 확인한다."""

import datetime
import json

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
