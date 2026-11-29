"""패키지 밖과 닿는 부분(API 조회, 로그 설정)을 확인한다. `live` 표식 시험만 실제 API를 부른다."""

import json
import logging

import pytest

from macwinua import _adapters, _chrome, _generator
from tests._support import RELEASES_PATH, CannedResponse, FakeVersionHistoryApi

FIRST_PAGE_TARGET = f"{RELEASES_PATH}?filter=endtime=none&pageSize=100"


def page(major: int, next_page_token: str) -> CannedResponse:
    """release 하나와 다음 쪽 표가 든 API 응답 한 쪽을 만든다. 표가 빈 문자열이면 마지막 쪽이다."""
    release = {"version": f"{major}.0.1.1", "fraction": 0.1, "fractionGroup": "1", "pinnable": False}
    return CannedResponse(json.dumps({"releases": [release], "nextPageToken": next_page_token}).encode())


def test_package_logger_has_null_handler() -> None:
    """패키지 로거에는 아무것도 하지 않는 처리기가 달려 있다. 로깅을 설정하지 않은 사용자의 stderr로 로그가 새지 않는다."""
    handlers = logging.getLogger("macwinua").handlers

    assert any(isinstance(handler, logging.NullHandler) for handler in handlers), f"NullHandler가 없음: {handlers}"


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
