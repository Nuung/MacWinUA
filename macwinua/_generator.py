"""출시 일정과 날짜로 Chrome 메이저를 정해 헤더 값을 만드는 생성기."""

import datetime
import random
from collections.abc import Callable, Mapping, Sequence

from macwinua import _chrome, _release_schedule

_SCHEDULE = _chrome.ReleaseSchedule(_release_schedule.SCHEDULE)
# 플랫폼을 주지 않았을 때 후보 가운데 하나를 고르는 함수다. 시험이 바꿔 끼울 수 있게 모듈 전역에 둔다.
_choose_platform: Callable[[Sequence[_chrome.Platform]], _chrome.Platform] = random.choice


def _today() -> datetime.date:
    """오늘 날짜를 UTC로 돌려준다. 새 메이저가 다수가 되는 때가 UTC 저녁이라 UTC 날짜로 센다."""
    return datetime.datetime.now(datetime.UTC).date()


class HeaderGenerator:
    """실제 Chrome이 보내는 것과 같은 헤더 값을 만든다."""

    def __init__(self, *, offline: bool = False) -> None:
        """`offline`이 참이면 네트워크와 파일을 쓰지 않고 내장 일정과 날짜만으로 메이저를 정한다.

        온라인 경로가 아직 없어 지금은 어느 값이든 그렇게 동작한다.
        """

    def user_agent(self, platform: _chrome.Platform | None = None, version: int | None = None) -> str:
        """Chrome 메이저에 맞는 User-Agent 값을 돌려준다.

        `platform`을 주지 않으면 mac과 win 가운데 하나를 고르고, `version`을 주지 않으면 오늘의 메이저를 쓴다.
        """
        return _chrome.user_agent(self._requested_platform(platform), self._requested_major(version))

    def get_headers(
        self,
        platform: _chrome.Platform | None = None,
        version: int | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        """Chrome 메이저에 맞는 최상위 탐색 헤더를 Chrome이 보내는 순서대로 돌려준다.

        `platform`을 주지 않으면 mac과 win 가운데 하나를 고른다.
        `version`을 주지 않으면 오늘의 메이저를 쓴다. 현재 메이저와 그 아래 둘만 받는다.
        `extra_headers`는 이름의 대소문자를 가리지 않고 얹는다. 같은 이름은 그 자리에서 바뀌고 새 이름은 끝에 붙는다.
        값을 빈 문자열이나 공백뿐인 문자열로 주면 그 이름의 헤더를 뺀다.
        매핑이 아니거나, 이름이나 값이 문자열이 아니거나, 이름이 비어 있거나, 이름이나 값에 줄바꿈이 있으면 `UAError`를 낸다.
        """
        headers = _chrome.navigation_headers(self._requested_platform(platform), self._requested_major(version))
        extra: Mapping[str, str] = {} if extra_headers is None else _chrome.check_extra_headers(extra_headers)
        return _chrome.merge_headers(headers, extra)

    def _requested_platform(self, platform: _chrome.Platform | None) -> _chrome.Platform:
        """요청한 플랫폼을 확인해 돌려준다. 주지 않았으면 받는 플랫폼 가운데 하나를 고른다."""
        if platform is None:
            # 고르는 함수도 부를 때마다 모듈 전역에서 찾는다.
            return _choose_platform(_chrome.PLATFORMS)
        return _chrome.check_platform(platform)

    def _requested_major(self, version: int | None) -> int:
        """요청한 버전을 확인해 돌려준다. 주지 않았으면 오늘의 메이저다."""
        current = self._current_major()
        if version is None:
            return current
        return _chrome.check_version(version, current)

    def _current_major(self) -> int:
        """오늘의 Chrome 메이저를 돌려준다."""
        # 일정과 날짜는 부를 때마다 모듈 전역에서 찾는다. 이미 만든 인스턴스에도 바뀐 값이 먹게 하려는 것이다.
        return _SCHEDULE.current_major(_today())
