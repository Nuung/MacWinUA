"""오늘의 Chrome 메이저를 정해 헤더 값을 만드는 생성기. 온라인 출처와 내장 출시 일정을 여기서 조립한다."""

import datetime
import logging
import os
import pathlib
import random
from collections.abc import Callable, Mapping, Sequence

from macwinua import _adapters, _chrome, _release_schedule

_LOGGER = logging.getLogger("macwinua")
_SCHEDULE = _chrome.ReleaseSchedule(_release_schedule.SCHEDULE, _release_schedule.GENERATED_ON)
# 플랫폼을 주지 않았을 때 후보 가운데 하나를 고르는 함수다. 시험이 바꿔 끼울 수 있게 모듈 전역에 둔다.
_choose_platform: Callable[[Sequence[_chrome.Platform]], _chrome.Platform] = random.choice


def _today() -> datetime.date:
    """오늘 날짜를 UTC로 돌려준다. 새 메이저가 다수가 되는 때가 UTC 저녁이라 UTC 날짜로 센다."""
    return datetime.datetime.now(datetime.UTC).date()


class HeaderGenerator:
    """실제 Chrome이 보내는 것과 같은 헤더 값을 만든다."""

    def __init__(
        self,
        *,
        offline: bool = False,
        cache_dir: str | os.PathLike[str] | None = None,
        cache_ttl: datetime.timedelta = datetime.timedelta(hours=24),
    ) -> None:
        """`offline`이 참이면 네트워크와 파일을 쓰지 않고 내장 일정과 날짜만으로 메이저를 정한다.

        환경 변수 `MACWINUA_OFFLINE`을 켜도 같다. 그 변수는 메이저를 정할 때마다 읽어, 만든 뒤에 켜거나 꺼도 먹는다.
        `offline`이 거짓이면 메이저가 필요할 때 Version History API에 묻고, 얻은 메이저를 `cache_ttl` 동안 다시 묻지 않고 쓴다.
        얻은 메이저는 `cache_dir`의 캐시 파일에도 적어 다른 인스턴스와 프로세스가 함께 쓴다.
        `cache_dir`를 주지 않으면 운영체제의 사용자 캐시 디렉터리 아래 `macwinua`(Windows는 `macwinua/Cache`)를 쓴다.
        `cache_ttl`이 0이면 부를 때마다 API에 묻고, 음수면 `UAError`를 낸다.
        `cache_ttl`이 `timedelta`가 아니거나 `cache_dir`가 문자열도 경로도 아니어도 `UAError`를 낸다.
        `cache_dir`가 빈 문자열이어도 `UAError`를 낸다. 상대 경로는 현재 디렉터리를 기준으로 그대로 쓴다.
        만들 때는 어느 쪽이든 네트워크와 파일을 쓰지 않는다.
        """
        if not isinstance(cache_ttl, datetime.timedelta):
            raise _chrome.UAError(f"cache_ttl must be a datetime.timedelta, got {cache_ttl!r} ({type(cache_ttl).__name__})")
        if cache_ttl < datetime.timedelta(0):
            raise _chrome.UAError(f"cache_ttl must be zero or greater, got {cache_ttl!r}")
        try:
            directory = None if cache_dir is None else pathlib.Path(cache_dir)
        except TypeError:
            kind = type(cache_dir).__name__
            raise _chrome.UAError(f"cache_dir must be a string or a path, got {cache_dir!r} ({kind})") from None
        # 빈 문자열은 경로로 바꾸면 현재 디렉터리가 되어, 캐시 파일이 뜻하지 않게 작업 디렉터리에 생긴다.
        if cache_dir == "":
            raise _chrome.UAError(
                "cache_dir must not be an empty string; to use the default cache directory, omit it or pass None"
            )
        # 메이저를 물어볼 온라인 조회다. 오프라인이면 없어서 내장 일정만 쓴다.
        self._live: Callable[[], int | None] | None = (
            None if offline else _adapters.LiveMajorSource(directory, cache_ttl).current_major
        )

    def user_agent(self, platform: _chrome.Platform | None = None, version: int | None = None) -> str:
        """Chrome 메이저에 맞는 User-Agent 값을 돌려준다.

        `platform`을 주지 않으면 mac과 win 가운데 하나를 고른다.
        `version`을 주지 않으면 오늘의 메이저를 쓴다. 현재 메이저와 그 아래 둘만 받는다.
        `platform`이 `"mac"`이나 `"win"`이 아니거나, `version`이 정수가 아니거나 받는 범위 밖이면 `UAError`를 낸다.
        불 값은 정수로 보지 않는다. 플랫폼과 버전의 타입은 오늘의 메이저를 API에 묻기 전에, 범위는 구한 뒤에 본다.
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
        매핑이 아니거나, 이름이나 값이 문자열이 아니거나, 이름이 비어 있으면 `UAError`를 낸다.
        이름에 HTTP token 글자가 아닌 것(공백, 콜론, 줄바꿈 등)이 있거나 값에 탭 말고 제어 문자가 있어도 `UAError`를 낸다.
        플랫폼, 버전의 타입, 추가 헤더는 오늘의 메이저를 API에 묻기 전에 보고, 버전의 범위는 구한 뒤에 본다.
        """
        requested_platform = self._requested_platform(platform)
        extra = {} if extra_headers is None else _chrome.check_extra_headers(extra_headers)
        headers = _chrome.navigation_headers(requested_platform, self._requested_major(version))
        return _chrome.merge_headers(headers, extra)

    def _requested_platform(self, platform: _chrome.Platform | None) -> _chrome.Platform:
        """요청한 플랫폼을 확인해 돌려준다. 주지 않았으면 받는 플랫폼 가운데 하나를 고른다."""
        if platform is None:
            return _choose_platform(_chrome.PLATFORMS)
        return _chrome.check_platform(platform)

    def _requested_major(self, version: int | None) -> int:
        """요청한 버전을 확인해 돌려준다. 주지 않았으면 오늘의 메이저다.

        정수인지는 오늘의 메이저를 구하기 전에, 허용 범위 안인지는 구한 뒤에 본다.
        """
        if version is None:
            return self._current_major()
        requested = _chrome.check_version_type(version)
        return _chrome.check_version(requested, self._current_major())

    def _current_major(self) -> int:
        """오늘의 Chrome 메이저를 돌려준다. 온라인 조회가 답을 내면 그 값이고, 아니면 내장 일정으로 어림한 값이다.

        내장 일정이 새것인 동안 온라인 조회의 답이 추정과 크게 다르면 그 답을 믿지 않고 추정을 쓴다.
        """
        # 일정과 날짜는 부를 때마다 모듈 전역에서 찾는다. 이미 만든 인스턴스에도 바뀐 값이 먹게 하려는 것이다.
        today = _today()
        # 오프라인 환경 변수도 부를 때마다 읽는다. 켜져 있으면 온라인 조회를 하지 않아 네트워크도 캐시 파일도 쓰지 않는다.
        live = None if _adapters.offline_from_env() else self._live
        major = _chrome.pick_major(today, live, _SCHEDULE)
        if _SCHEDULE.distrusts(major, today):
            estimate = _SCHEDULE.current_major(today)
            _LOGGER.debug(
                "Major %d from the online source is far from the built-in schedule estimate %d, using the estimate",
                major,
                estimate,
            )
            return estimate
        return major
