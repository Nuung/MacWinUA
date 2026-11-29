"""Chrome 값 규칙을 Chromium 소스와 실제 Chrome에서 얻은 기대값으로 확인한다."""

import pytest

from macwinua import _chrome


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
