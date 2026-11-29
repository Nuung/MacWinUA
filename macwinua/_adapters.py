"""패키지 밖 세계와 닿는 부분. Version History API에 물어 지금 배포 중인 Chrome release를 알아 온다."""

import dataclasses
import datetime
import http.client
import importlib.metadata
import json
import logging
import os
import pathlib
import tempfile
import urllib.parse
import urllib.request
from typing import Any, Self

from macwinua import _chrome

_LOGGER = logging.getLogger("macwinua")
# 사용자가 로깅을 설정하지 않았을 때 라이브러리 로그가 stderr로 새지 않게, 아무것도 하지 않는 처리기를 달아 둔다.
_LOGGER.addHandler(logging.NullHandler())
# 시험이 가짜 서버로 돌릴 수 있게 부를 때마다 모듈 전역에서 찾는다.
API_BASE_URL = "https://versionhistory.googleapis.com"
# 배포가 끝나지 않은 win64 stable release만 묻는다. 데스크톱 stable은 플랫폼마다 같은 때 같은 비율로 풀리고,
# 라이브러리가 내는 Windows UA가 `Win64; x64`라서 win이 아니라 win64를 본다.
# https://developer.chrome.com/docs/web-platform/versionhistory/reference
_RELEASES_QUERY = "/v1/chrome/platforms/win64/channels/stable/versions/all/releases?filter=endtime=none&pageSize=100"
# 연결과 읽기가 각각 이 시간(초)을 넘기면 그만둔다.
_SOCKET_TIMEOUT_SECONDS = 2.0
# API 요청의 User-Agent에 적어, API를 운영하는 쪽이 요청을 보낸 프로그램을 찾아볼 수 있게 한다.
_REPOSITORY_URL = "https://github.com/Nuung/MacWinUA"
# 응답이 여러 쪽으로 나뉘어 오면 이만큼까지만 따라간다. 2026-11-29에 잰 응답은 release 8개가 한 쪽에 다 들어 있었다.
_MAX_PAGES = 5
# 응답 본문은 한 쪽에 이 바이트 수까지만 읽는다. 2026-11-29에 잰 응답은 3 KiB쯤이었다.
_MAX_RESPONSE_BYTES = 1024 * 1024
# 캐시 디렉터리 안의 파일 이름과 그 파일의 형식 번호다. 형식을 바꾸면 번호를 올려 옛 파일을 읽지 않게 한다.
_CACHE_FILE_NAME = "chrome-stable-major.json"
_CACHE_SCHEMA = 1


def _now() -> datetime.datetime:
    """지금 시각을 UTC로 돌려준다. 시험이 바꿔 끼울 수 있게 부를 때마다 모듈 전역에서 찾는다."""
    return datetime.datetime.now(datetime.UTC)


def package_version() -> str:
    """설치된 이 패키지의 버전을 돌려준다. 버전은 `pyproject.toml` 한 곳에만 적고 여기서는 설치 정보에서 읽는다."""
    return importlib.metadata.version("macwinua")


def _fetch_page(page_token: str) -> dict[str, Any]:
    """배포 중 release 응답의 한 쪽을 받아 온다. 다음 쪽 표를 주면 그 쪽을 묻는다."""
    url = API_BASE_URL + _RELEASES_QUERY
    if page_token:
        url += "&pageToken=" + urllib.parse.quote(page_token, safe="")
    request = urllib.request.Request(url, headers={"User-Agent": f"macwinua/{package_version()} (+{_REPOSITORY_URL})"})
    with urllib.request.urlopen(request, timeout=_SOCKET_TIMEOUT_SECONDS) as response:
        # 상한보다 한 바이트 더 읽어 보아, 그만큼 읽히면 본문이 상한을 넘은 것이다.
        body = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(body) > _MAX_RESPONSE_BYTES:
        raise ValueError(f"API 응답 본문이 상한 {_MAX_RESPONSE_BYTES}바이트를 넘는다")
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError(f"API 응답이 JSON 객체가 아니다: {type(payload).__name__}")
    return payload


def fetch_serving_releases() -> list[_chrome.ServingRelease]:
    """Version History API에서 지금 배포 중인 win64 stable release를 받아 온다.

    응답에 다음 쪽 표가 있으면 따라가며 모으고, 다섯 쪽에서 멈춘다.
    연결이나 HTTP가 실패하면 `OSError`나 `http.client.HTTPException`을 낸다.
    응답이 너무 크거나 읽을 수 없으면 `ValueError`를, JSON이 너무 깊게 겹쳐 있으면 `RecursionError`를 낸다.
    """
    releases: list[_chrome.ServingRelease] = []
    page_token = ""
    for _ in range(_MAX_PAGES):
        payload = _fetch_page(page_token)
        entries = payload.get("releases")
        if not isinstance(entries, list):
            raise ValueError(f"API 응답의 releases가 목록이 아니다: {type(entries).__name__}")
        releases.extend(_chrome.ServingRelease.from_api(entry) for entry in entries)
        next_page_token = payload.get("nextPageToken")
        if not next_page_token:
            break
        if not isinstance(next_page_token, str):
            raise ValueError(f"API 응답의 nextPageToken이 문자열이 아니다: {type(next_page_token).__name__}")
        page_token = next_page_token
    return releases


@dataclasses.dataclass(frozen=True, slots=True)
class _FetchedMajor:
    """API에서 얻은 다수 메이저와 그것을 얻은 시각. 캐시 파일에 적는 내용이다."""

    major: int
    fetched_at: datetime.datetime

    @classmethod
    def from_cache(cls, content: object) -> Self | None:
        """캐시 파일에서 꺼낸 JSON 값을 읽는다. 형식 번호가 다르거나 메이저나 시각의 모양이 틀리면 `None`이다."""
        if not isinstance(content, dict) or content.get("schema") != _CACHE_SCHEMA:
            return None
        major = content.get("major")
        fetched_at = content.get("fetched_at")
        # 불 값은 정수의 하위 타입이라 따로 거른다.
        if isinstance(major, bool) or not isinstance(major, int) or not isinstance(fetched_at, str):
            return None
        try:
            moment = datetime.datetime.fromisoformat(fetched_at)
        except ValueError:
            return None
        # 시각대가 없는 시각은 지금 시각과 견줄 수 없다.
        return None if moment.tzinfo is None else cls(major, moment)

    def is_fresh(self, now: datetime.datetime, ttl: datetime.timedelta) -> bool:
        """얻은 지 유효 기간이 지나지 않았으면 참이다. 유효 기간이 0이면 늘 거짓이고, 얻은 시각이 미래여도 거짓이다."""
        return datetime.timedelta(0) <= now - self.fetched_at < ttl

    def to_cache(self) -> dict[str, Any]:
        """캐시 파일에 적을 JSON 값을 돌려준다. 시각은 UTC ISO 8601 문자열이다."""
        return {"schema": _CACHE_SCHEMA, "major": self.major, "fetched_at": self.fetched_at.isoformat()}


def _read_cache(path: pathlib.Path) -> _FetchedMajor | None:
    """캐시 파일을 한 번 읽어 돌려준다. 파일이 없거나, 읽을 수 없거나, 형식이 틀리면 예외 없이 `None`이다."""
    try:
        content = json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        return None
    return _FetchedMajor.from_cache(content)


def _write_cache(path: pathlib.Path, fetched: _FetchedMajor) -> None:
    """캐시 파일을 통째로 바꿔 쓴다. 디렉터리가 없으면 만들고, 같은 디렉터리의 임시 파일에 다 쓴 뒤 이름을 바꿔 넣는다.

    이름 바꾸기는 한 번에 일어나므로, 함께 읽는 다른 프로세스가 반쯤 쓰인 파일을 보지 않는다.
    쓰지 못하면 있던 파일을 그대로 두고, 예외 없이 까닭을 DEBUG 로그로 남긴다.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(fetched.to_cache(), file)
            os.replace(temporary, path)
        finally:
            # 이름을 바꿨으면 임시 파일은 이미 없다. 바꾸지 못했으면 여기서 치운다.
            pathlib.Path(temporary).unlink(missing_ok=True)
    except OSError as error:
        _LOGGER.debug("캐시 파일을 쓰지 못했다: %r", error)


class LiveMajorSource:
    """Version History API의 배포 비율로 오늘의 Chrome 메이저를 알려 주는 출처.

    얻은 메이저는 유효 기간 동안 기억해 두고 파일 캐시에도 적어, 그동안은 API에 다시 묻지 않는다.
    """

    def __init__(self, cache_dir: pathlib.Path | None, cache_ttl: datetime.timedelta) -> None:
        """`cache_dir`는 캐시 파일을 둘 디렉터리다. `None`이면 파일 캐시를 쓰지 않는다. 만들 때는 파일을 건드리지 않는다.

        `cache_ttl`은 얻은 메이저를 다시 묻지 않고 쓰는 기간이다. 0이면 부를 때마다 API에 묻는다.
        """
        self._cache_file = None if cache_dir is None else cache_dir / _CACHE_FILE_NAME
        self._cache_ttl = cache_ttl
        self._memo: _FetchedMajor | None = None

    def current_major(self, today: datetime.date) -> int | None:
        """지금 가장 많은 사용자가 받는 메이저를 돌려준다. API가 지금 상태를 알려 주므로 날짜는 쓰지 않는다.

        기억해 둔 메이저의 유효 기간이 남았으면 그것을 돌려주고, 아니면 파일 캐시와 API에서 새로 얻는다.
        얻지 못하면 예외를 내지 않고 `None`을 돌려준다.
        """
        now = _now()
        if self._memo is not None and self._memo.is_fresh(now, self._cache_ttl):
            return self._memo.major
        fetched = self._load(now)
        if fetched is None:
            return None
        self._memo = fetched
        return fetched.major

    def _load(self, now: datetime.datetime) -> _FetchedMajor | None:
        """유효 기간이 남은 파일 캐시가 있으면 그것을, 없으면 API에 물어 얻은 메이저를 돌려준다. 파일은 한 번만 읽는다.

        API에서 얻은 메이저는 파일 캐시에 적는다. API에 닿지 못하거나 응답을 읽을 수 없으면 까닭을 DEBUG 로그로 남기고
        `None`을 돌려준다. 응답은 읽었지만 다수 메이저를 정할 수 없을 때도 같다. 정한 메이저도 DEBUG 로그로 남긴다.
        """
        if self._cache_file is not None:
            cached = _read_cache(self._cache_file)
            if cached is not None and cached.is_fresh(now, self._cache_ttl):
                return cached
        try:
            releases = fetch_serving_releases()
        except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
            _LOGGER.debug("Version History API에서 배포 중인 release를 받지 못했다: %r", error)
            return None
        major = _chrome.dominant_major(releases)
        if major is None:
            _LOGGER.debug("API 응답으로 다수 메이저를 정하지 못해 일정 추정에 맡긴다: release %d개", len(releases))
            return None
        _LOGGER.debug("Version History API의 배포 비율로 정한 메이저는 %d이다", major)
        fetched = _FetchedMajor(major, now)
        if self._cache_file is not None:
            _write_cache(self._cache_file, fetched)
        return fetched
