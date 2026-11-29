"""출시 일정과 날짜로 Chrome 메이저를 정해 헤더 값을 만드는 생성기."""

import datetime
from collections.abc import Mapping

from macwinua import _chrome, _release_schedule

_SCHEDULE = _chrome.ReleaseSchedule(_release_schedule.SCHEDULE)


def _today() -> datetime.date:
    """오늘 날짜를 UTC로 돌려준다. 새 메이저가 다수가 되는 때가 UTC 저녁이라 UTC 날짜로 센다."""
    return datetime.datetime.now(datetime.UTC).date()


class HeaderGenerator:
    """실제 Chrome이 보내는 것과 같은 헤더 값을 만든다."""

    def __init__(self, *, offline: bool = False) -> None:
        """`offline`이 참이면 네트워크와 파일을 쓰지 않고 내장 일정과 날짜만으로 메이저를 정한다.

        온라인 경로가 아직 없어 지금은 어느 값이든 그렇게 동작한다.
        """

    def user_agent(self, platform: _chrome.Platform) -> str:
        """오늘의 Chrome 메이저로 만든 User-Agent 값을 돌려준다."""
        return _chrome.user_agent(platform, self._current_major())

    def get_headers(self, platform: _chrome.Platform, extra_headers: Mapping[str, str] | None = None) -> dict[str, str]:
        """오늘의 Chrome 메이저로 만든 최상위 탐색 헤더를 Chrome이 보내는 순서대로 돌려준다.

        `extra_headers`는 이름의 대소문자를 가리지 않고 얹는다. 같은 이름은 그 자리에서 바뀌고 새 이름은 끝에 붙는다.
        값을 빈 문자열로 주면 그 이름의 헤더를 뺀다.
        """
        headers = _chrome.navigation_headers(platform, self._current_major())
        return _chrome.merge_headers(headers, extra_headers or {})

    def _current_major(self) -> int:
        """오늘의 Chrome 메이저를 돌려준다."""
        # 일정과 날짜는 부를 때마다 모듈 전역에서 찾는다. 이미 만든 인스턴스에도 바뀐 값이 먹게 하려는 것이다.
        return _SCHEDULE.estimate_major(_today())
