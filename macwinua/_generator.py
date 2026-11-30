"""Generator that decides today's Chrome major and builds the header values.

The online source and the built-in release schedule are wired together here.
"""

import datetime
import logging
import os
import pathlib
import random
from collections.abc import Callable, Mapping, Sequence

from macwinua import _adapters, _chrome, _release_schedule

_LOGGER = logging.getLogger("macwinua")
_SCHEDULE = _chrome.ReleaseSchedule(_release_schedule.SCHEDULE, _release_schedule.GENERATED_ON)
# Function that picks one of the candidates when no platform is given. It is a module global so tests can replace it.
_choose_platform: Callable[[Sequence[_chrome.Platform]], _chrome.Platform] = random.choice


def _today() -> datetime.date:
    """Return today's date in UTC. A new major becomes dominant in the UTC evening, so days are counted by the UTC date."""
    return datetime.datetime.now(datetime.UTC).date()


class HeaderGenerator:
    """Build header values identical to the ones real Chrome sends."""

    def __init__(
        self,
        *,
        offline: bool = False,
        cache_dir: str | os.PathLike[str] | None = None,
        cache_ttl: datetime.timedelta = datetime.timedelta(hours=24),
    ) -> None:
        """With `offline` true, the major comes from the built-in schedule and the date only, with no network and no files.

        Turning on the environment variable `MACWINUA_OFFLINE` has the same effect. The variable is read each time a major is
        decided, so turning it on or off after creation takes effect.
        With `offline` false, it fetches from the Version History API when it needs a major and reuses that major for
        `cache_ttl` without fetching again.
        The fetched major is also written to a cache file in `cache_dir`, which other instances and processes share.
        Without `cache_dir`, it uses `macwinua` (on Windows `macwinua/Cache`) under the operating system's user cache directory.
        A `cache_ttl` of 0 fetches from the API on every call. A negative `cache_ttl` raises `UAError`.
        It also raises `UAError` when `cache_ttl` is not a `timedelta` or `cache_dir` is neither a string nor a path.
        An empty string for `cache_dir` raises `UAError` too. A relative path is used as given, relative to the current directory.
        Creating a generator uses no network and no files in either mode.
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
        # As a path, an empty string becomes the current directory, so the cache file would land in the working directory.
        if cache_dir == "":
            raise _chrome.UAError(
                "cache_dir must not be an empty string; to use the default cache directory, omit it or pass None"
            )
        # The online fetch that asks for the major. Offline there is none, so only the built-in schedule is used.
        self._live: Callable[[], int | None] | None = (
            None if offline else _adapters.LiveMajorSource(directory, cache_ttl).current_major
        )

    def user_agent(self, platform: _chrome.Platform | None = None, version: int | None = None) -> str:
        """Return the User-Agent value for a Chrome major.

        Without `platform`, it picks one of mac and win.
        Without `version`, it uses today's major. Only the current major and the two below it are accepted.
        It raises `UAError` when `platform` is not `"mac"` or `"win"`, or when `version` is not an integer or is out of range.
        A bool does not count as an integer. The platform and the version type are checked before today's major is fetched
        from the API, and the range after.
        """
        return _chrome.user_agent(self._requested_platform(platform), self._requested_major(version))

    def get_headers(
        self,
        platform: _chrome.Platform | None = None,
        version: int | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        """Return the top-level navigation headers for a Chrome major, in the order Chrome sends them.

        Without `platform`, it picks one of mac and win.
        Without `version`, it uses today's major. Only the current major and the two below it are accepted.
        `extra_headers` are laid over the headers with names compared case-insensitively. A matching name is replaced in
        place, and a new name goes at the end.
        A value that is an empty string or only whitespace removes the header with that name.
        It raises `UAError` when `extra_headers` is not a mapping, when a name or value is not a string, or when a name is empty.
        It also raises `UAError` when a name has a character outside the HTTP token characters (a space, colon, line break,
        and so on) or a value has a control character other than the tab.
        The platform, the version type, and the extra headers are checked before today's major is fetched from the API,
        and the version range after.
        """
        requested_platform = self._requested_platform(platform)
        extra = {} if extra_headers is None else _chrome.check_extra_headers(extra_headers)
        headers = _chrome.navigation_headers(requested_platform, self._requested_major(version))
        return _chrome.merge_headers(headers, extra)

    def _requested_platform(self, platform: _chrome.Platform | None) -> _chrome.Platform:
        """Check and return the requested platform. When none is given, pick one of the accepted platforms."""
        if platform is None:
            return _choose_platform(_chrome.PLATFORMS)
        return _chrome.check_platform(platform)

    def _requested_major(self, version: int | None) -> int:
        """Check and return the requested version. When none is given, return today's major.

        Whether it is an integer is checked before today's major is found, and whether it is in the allowed range after.
        """
        if version is None:
            return self._current_major()
        requested = _chrome.check_version_type(version)
        return _chrome.check_version(requested, self._current_major())

    def _current_major(self) -> int:
        """Return today's Chrome major: the online fetch's answer when there is one, otherwise the built-in schedule estimate.

        While the built-in schedule is fresh, an online answer far from the estimate is not trusted and the estimate is used.
        """
        # The schedule and the date are looked up in the module globals on every call, so a change also reaches
        # instances created earlier.
        today = _today()
        # The offline environment variable is also read on every call. When it is on, there is no online fetch, so neither
        # the network nor the cache file is used.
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
