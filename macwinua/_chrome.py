"""Chrome이 보내는 값의 규칙. 네트워크, 파일, 시계를 쓰지 않는다."""

import dataclasses
import datetime
from collections.abc import Mapping
from typing import Literal

Platform = Literal["mac", "win"]

# Chromium은 운영체제 버전과 상관없이 플랫폼마다 고정된 토큰을 보낸다(`GetUnifiedPlatform`).
# https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/components/embedder_support/user_agent_utils.cc
_PLATFORM_TOKENS: dict[Platform, str] = {
    "mac": "Macintosh; Intel Mac OS X 10_15_7",
    "win": "Windows NT 10.0; Win64; x64",
}


def user_agent(platform: Platform, major: int) -> str:
    """플랫폼과 메이저에 맞는 User-Agent 값을 돌려준다. 부 버전 아래는 Chrome처럼 0으로 채운다."""
    token = _PLATFORM_TOKENS[platform]
    return f"Mozilla/5.0 ({token}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"


# GREASE 브랜드의 글자와 버전, 브랜드 셋의 자리 순열은 Chromium 표를 그대로 옮겼다. 씨앗은 메이저다.
# (`GetGreasedUserAgentBrandVersion`, `GetRandomOrder`, 위와 같은 파일)
_GREASE_CHARACTERS = (" ", "(", ":", "-", ".", "/", ")", ";", "=", "?", "_")
_GREASE_VERSIONS = ("8", "99", "24")
_BRAND_ORDERS = ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0))


def grease_brand(major: int) -> tuple[str, str]:
    """실제 브랜드가 아닌 GREASE 브랜드의 이름과 버전을 돌려준다. 메이저마다 달라진다."""
    first = _GREASE_CHARACTERS[major % len(_GREASE_CHARACTERS)]
    second = _GREASE_CHARACTERS[(major + 1) % len(_GREASE_CHARACTERS)]
    return f"Not{first}A{second}Brand", _GREASE_VERSIONS[major % len(_GREASE_VERSIONS)]


def sec_ch_ua(major: int) -> str:
    """메이저에 맞는 `sec-ch-ua` 값을 돌려준다. 브랜드 셋의 순서도 메이저마다 달라진다."""
    brands = [grease_brand(major), ("Chromium", str(major)), ("Google Chrome", str(major))]
    ordered = list(brands)
    # 순열의 i번째 값은 i번째 브랜드가 갈 자리다(`ShuffleBrandList`).
    for brand, position in zip(brands, _BRAND_ORDERS[major % len(_BRAND_ORDERS)], strict=True):
        ordered[position] = brand
    return ", ".join(f'"{name}";v="{version}"' for name, version in ordered)


# `sec-ch-ua-platform`에 들어가는 플랫폼 이름이다(`user_agent_utils.cc`의 `GetPlatformForUAMetadata`).
_CLIENT_HINT_PLATFORMS: dict[Platform, str] = {"mac": '"macOS"', "win": '"Windows"'}
# 탐색 요청의 `Accept` 값이다(`kFrameAcceptHeaderValueWithJxl`에 서명 교환 접미사를 붙인 것).
# https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/content/common/content_constants_internal.h
_NAVIGATION_ACCEPT = (
    "text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,"
    "application/signed-exchange;v=b3;q=0.7"
)


def navigation_headers(platform: Platform, major: int) -> dict[str, str]:
    """사용자가 주소창에 입력한 최상위 탐색에 Chrome이 보내는 헤더를 보내는 순서대로 돌려준다.

    이름의 대소문자는 HTTP/1.1로 보낼 때의 꼴이고, 맨 끝의 `Priority`는 HTTP/2에서만 나간다.
    """
    return {
        "sec-ch-ua": sec_ch_ua(major),
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": _CLIENT_HINT_PLATFORMS[platform],
        "Upgrade-Insecure-Requests": "1",
        "User-Agent": user_agent(platform, major),
        "Accept": _NAVIGATION_ACCEPT,
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-User": "?1",
        "Sec-Fetch-Dest": "document",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Accept-Language": "en-US,en;q=0.9",
        "Priority": "u=0, i",
    }


def merge_headers(base: Mapping[str, str], extra: Mapping[str, str]) -> dict[str, str]:
    """기본 헤더에 추가 헤더를 얹은 새 사전을 돌려준다. 이름은 대소문자 없이 견준다.

    같은 이름이 있으면 그 자리에서 추가 헤더의 이름과 값으로 바꾸고, 없으면 끝에 붙인다.
    추가 헤더의 값이 빈 문자열이면 그 이름의 헤더를 뺀다. 값이 빈 헤더는 내지 않는다.
    """
    merged = list(base.items())
    for name, value in extra.items():
        positions = [index for index, (existing, _) in enumerate(merged) if existing.lower() == name.lower()]
        if positions:
            merged[positions[0]] = (name, value)
        else:
            merged.append((name, value))
    return {name: value for name, value in merged if value}


@dataclasses.dataclass(frozen=True, slots=True)
class ReleaseSchedule:
    """Chrome stable 출시 일정. 메이저와 stable 날짜의 쌍을 날짜가 이른 것부터 가진다."""

    _entries: tuple[tuple[int, datetime.date], ...]

    def estimate_major(self, today: datetime.date) -> int:
        """오늘까지 stable 날짜가 지난 메이저 가운데 가장 늦은 것을 돌려준다."""
        released = [major for major, stable_date in self._entries if stable_date <= today]
        return released[-1]
