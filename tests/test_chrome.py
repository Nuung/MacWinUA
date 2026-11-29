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
