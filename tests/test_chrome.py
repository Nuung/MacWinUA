"""Chrome 값 규칙을 Chromium 소스와 실제 Chrome에서 얻은 기대값으로 확인한다."""

import datetime

import pytest

from macwinua import _chrome

# 손으로 만든 작은 일정표다. 세 메이저가 두 주 간격으로 화요일에 stable이 된다.
SMALL_SCHEDULE = _chrome.ReleaseSchedule(
    (
        (100, datetime.date(2030, 1, 8)),
        (101, datetime.date(2030, 1, 22)),
        (102, datetime.date(2030, 2, 5)),
    )
)
# 끝 간격만 네 주인 일정표다. 연말처럼 간격이 두 주보다 길 때 끝 항목 앞에서 이어 세지 않는지 본다.
UNEVEN_SCHEDULE = _chrome.ReleaseSchedule(
    (
        (100, datetime.date(2030, 1, 8)),
        (101, datetime.date(2030, 1, 22)),
        (102, datetime.date(2030, 2, 19)),
    )
)


@pytest.mark.parametrize(
    ("platform", "token"),
    [
        pytest.param("mac", "Macintosh; Intel Mac OS X 10_15_7", id="mac"),
        pytest.param("win", "Windows NT 10.0; Win64; x64", id="win"),
    ],
)
def test_r002_platform_token_matches_chromium_unified_platform(platform: _chrome.Platform, token: str) -> None:
    """R-002: UA의 플랫폼 토큰은 Chromium `GetUnifiedPlatform`이 돌려주는 고정 값이고, 메이저는 제품 토큰에만 들어간다."""
    user_agent = _chrome.user_agent(platform, 157)

    expected = f"Mozilla/5.0 ({token}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
    assert user_agent == expected, f"{platform} UA가 Chromium 소스의 틀과 토큰으로 만든 값과 다름: {user_agent}"


def test_grease_brand_matches_chromium_unittest_vectors() -> None:
    """GREASE 브랜드와 브랜드 셋 목록은 Chromium `user_agent_utils_unittest.cc`의 기대값과 같다."""
    assert _chrome.grease_brand(84) == ("Not;A=Brand", "8"), f"씨앗 84의 GREASE 브랜드가 다름: {_chrome.grease_brand(84)}"
    assert _chrome.grease_brand(86) == ("Not?A_Brand", "24"), f"씨앗 86의 GREASE 브랜드가 다름: {_chrome.grease_brand(86)}"
    # Chromium 시험은 제품 브랜드 자리에 "Totally A Brand"를 넣는다. 여기서는 그 자리가 Google Chrome이다.
    assert _chrome.sec_ch_ua(84) == '"Not;A=Brand";v="8", "Chromium";v="84", "Google Chrome";v="84"', (
        f"씨앗 84의 브랜드 셋 목록이 다름: {_chrome.sec_ch_ua(84)}"
    )


def test_grease_brand_uses_first_table_character_at_major_154() -> None:
    """메이저가 11의 배수이면 GREASE 문자표의 첫 칸(공백)과 둘째 칸(여는 괄호)을 쓴다. 154로 손계산했다.

    154를 11로 나눈 나머지는 0, 3으로 나눈 나머지는 1(버전 99), 6으로 나눈 나머지는 4(GREASE 브랜드가 맨 뒤)다.
    """
    assert _chrome.grease_brand(154) == ("Not A(Brand", "99"), f"메이저 154의 GREASE 브랜드가 다름: {_chrome.grease_brand(154)}"
    assert _chrome.sec_ch_ua(154) == '"Chromium";v="154", "Google Chrome";v="154", "Not A(Brand";v="99"', (
        f"메이저 154의 sec-ch-ua가 손계산과 다름: {_chrome.sec_ch_ua(154)}"
    )


@pytest.mark.parametrize(
    ("major", "expected"),
    [
        pytest.param(156, '"Not:A-Brand";v="8", "Chromium";v="156", "Google Chrome";v="156"', id="156"),
        pytest.param(157, '"Not-A.Brand";v="99", "Google Chrome";v="157", "Chromium";v="157"', id="157"),
        pytest.param(158, '"Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"', id="158"),
        pytest.param(159, '"Google Chrome";v="159", "Not/A)Brand";v="8", "Chromium";v="159"', id="159"),
        pytest.param(160, '"Chromium";v="160", "Google Chrome";v="160", "Not)A;Brand";v="99"', id="160"),
        pytest.param(161, '"Google Chrome";v="161", "Chromium";v="161", "Not;A=Brand";v="24"', id="161"),
    ],
)
def test_r003_sec_ch_ua_order_depends_on_major(major: int, expected: str) -> None:
    """R-003: 브랜드 순서와 GREASE 브랜드는 메이저마다 바뀐다. 이어진 여섯 메이저가 순열 여섯 가지를 한 번씩 쓴다.

    기대값은 Chromium 소스의 표를 손으로 계산했고, 158은 실제 Chrome 캡처와 같다.
    """
    assert _chrome.sec_ch_ua(major) == expected, f"메이저 {major}의 sec-ch-ua가 손계산과 다름: {_chrome.sec_ch_ua(major)}"


def test_navigation_header_names_and_order() -> None:
    """탐색 헤더는 Chrome이 HTTP/2 최상위 탐색에 보내는 13개이고 순서도 같다. 이름의 대소문자는 HTTP/1.1로 보낼 때의 꼴이다."""
    headers = _chrome.navigation_headers("mac", 158)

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
        "Accept-Encoding",
        "Accept-Language",
        "Priority",
    ], f"탐색 헤더의 이름이나 순서가 Chrome과 다름: {list(headers)}"


def test_merge_headers_ignores_case() -> None:
    """병합은 이름을 대소문자 없이 견준다. 겹치면 제자리에서 새 이름과 값으로 바꾸고, 겹치지 않으면 끝에 붙인다."""
    base = {"User-Agent": "기본 UA", "Accept": "*/*", "Priority": "u=0, i"}

    merged = _chrome.merge_headers(base, {"ACCEPT": "text/html", "X-New": "1", "user-agent": "바꾼 UA"})

    assert list(merged.items()) == [
        ("user-agent", "바꾼 UA"),
        ("ACCEPT", "text/html"),
        ("Priority", "u=0, i"),
        ("X-New", "1"),
    ], f"병합한 헤더의 이름, 순서, 값이 다름: {list(merged.items())}"
    assert base == {"User-Agent": "기본 UA", "Accept": "*/*", "Priority": "u=0, i"}, f"받은 기본 헤더를 고침: {base}"


def test_merge_headers_collapses_extra_names_differing_only_in_case() -> None:
    """추가 헤더 안에 대소문자만 다른 이름이 둘이면 뒤의 것 하나만 남는다. 기본 헤더에 없는 이름이어도 그렇다."""
    base = {"Accept": "*/*"}

    merged = _chrome.merge_headers(base, {"accept": "text/html", "X-Token": "첫째", "ACCEPT": "image/avif", "x-token": "둘째"})

    assert list(merged.items()) == [("ACCEPT", "image/avif"), ("x-token", "둘째")], (
        f"대소문자만 다른 추가 헤더가 뒤의 것 하나로 남지 않음: {list(merged.items())}"
    )


def test_release_schedule_estimate_before_first_entry() -> None:
    """일정표의 첫 메이저가 다수가 되기 전 날짜에는 그 바로 앞 메이저를 돌려준다. 더 앞으로 거슬러 세지는 않는다."""
    day_before_majority = SMALL_SCHEDULE.current_major(datetime.date(2030, 1, 13))
    long_before = SMALL_SCHEDULE.current_major(datetime.date(2029, 6, 1))

    assert day_before_majority == 99, f"첫 메이저 100이 다수가 되기 하루 전의 추정이 99가 아님: {day_before_majority}"
    assert long_before == 99, f"일정표보다 한참 앞 날짜의 추정이 99가 아님: {long_before}"


@pytest.mark.parametrize(
    ("today", "major"),
    [
        # 끝 메이저 102는 02-05에 stable이 되고 엿새 뒤인 02-11에 다수가 된다. 그 뒤로는 14일마다 하나씩 오른다.
        pytest.param(datetime.date(2030, 2, 11), 102, id="last-entry-majority-day"),
        pytest.param(datetime.date(2030, 2, 24), 102, id="13-days-later"),
        pytest.param(datetime.date(2030, 2, 25), 103, id="14-days-later"),
        pytest.param(datetime.date(2030, 3, 10), 103, id="27-days-later"),
        pytest.param(datetime.date(2030, 3, 11), 104, id="28-days-later"),
    ],
)
def test_release_schedule_extrapolates_14_days_past_end(today: datetime.date, major: int) -> None:
    """일정표가 끝난 뒤의 날짜에는 끝 메이저에서 두 주마다 하나씩 올려 센다."""
    estimated = SMALL_SCHEDULE.current_major(today)

    assert estimated == major, f"{today}의 추정이 다름(기대 {major}): {estimated}"


@pytest.mark.parametrize(
    ("today", "major"),
    [
        # 101은 01-22에, 끝 메이저 102는 네 주 뒤인 02-19에 stable이 된다. 102가 다수가 되는 날은 엿새 뒤인 02-25다.
        pytest.param(datetime.date(2030, 2, 11), 101, id="14-days-into-long-gap"),
        pytest.param(datetime.date(2030, 2, 24), 101, id="day-before-last-entry-majority"),
        pytest.param(datetime.date(2030, 2, 25), 102, id="last-entry-majority-day"),
        pytest.param(datetime.date(2030, 3, 11), 103, id="14-days-past-last-entry"),
    ],
)
def test_release_schedule_extrapolates_only_from_last_entry(today: datetime.date, major: int) -> None:
    """두 주 주기로 이어 세는 것은 끝 항목이 다수가 된 뒤부터다. 그 앞의 긴 간격에서는 일정표의 메이저를 그대로 쓴다."""
    estimated = UNEVEN_SCHEDULE.current_major(today)

    assert estimated == major, f"{today}의 추정이 다름(기대 {major}): {estimated}"


def test_release_schedule_lag_boundary_day() -> None:
    """새 메이저는 stable 날짜에서 엿새째 되는 날부터 센다. 그 전날까지는 앞 메이저다."""
    fifth_day = SMALL_SCHEDULE.current_major(datetime.date(2030, 1, 27))
    sixth_day = SMALL_SCHEDULE.current_major(datetime.date(2030, 1, 28))

    assert fifth_day == 100, f"101이 stable이 되고 닷새째의 추정이 100이 아님: {fifth_day}"
    assert sixth_day == 101, f"101이 stable이 되고 엿새째의 추정이 101이 아님: {sixth_day}"


def test_allowed_majors_are_current_and_two_below() -> None:
    """요청할 수 있는 메이저는 현재 메이저와 그 아래 둘, 모두 셋이다."""
    allowed = _chrome.allowed_majors(158)

    assert sorted(allowed) == [156, 157, 158], f"158일 때 허용 메이저가 156, 157, 158이 아님: {allowed}"
