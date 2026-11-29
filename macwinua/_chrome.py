"""Chrome이 보내는 값의 규칙. 네트워크, 파일, 시계를 쓰지 않는다."""

import dataclasses
import datetime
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


@dataclasses.dataclass(frozen=True, slots=True)
class ReleaseSchedule:
    """Chrome stable 출시 일정. 메이저와 stable 날짜의 쌍을 날짜가 이른 것부터 가진다."""

    _entries: tuple[tuple[int, datetime.date], ...]

    def estimate_major(self, today: datetime.date) -> int:
        """오늘까지 stable 날짜가 지난 메이저 가운데 가장 늦은 것을 돌려준다."""
        released = [major for major, stable_date in self._entries if stable_date <= today]
        return released[-1]
