"""패키지 밖 세계와 닿는 부분. Version History API에 물어 지금 배포 중인 Chrome release를 알아 오고 파일 캐시에 적어 둔다.

API에 묻는 일은 뒤에서 도는 스레드가 맡는다. 부르는 쪽은 정해 둔 마감까지만 기다린다.
"""

import dataclasses
import datetime
import http.client
import importlib.metadata
import json
import logging
import os
import pathlib
import stat
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import weakref
from typing import IO, Any, Self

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
# 메이저를 묻는 호출이 조회를 기다려 주는 시간(초)이다. 넘기면 조회는 뒤에서 계속하고 호출은 일정 추정으로 돌아간다.
# 연결 앞의 이름 조회에는 소켓 시간 제한이 듣지 않아, 호출 쪽이 기다리는 시간은 이 마감으로 따로 묶는다.
_FETCH_DEADLINE_SECONDS = 2.0
_FETCH_THREAD_NAME = "macwinua-fetch"
# 조회가 실패하면 이 시간 동안은 API에 다시 묻지 않는다. 네트워크가 없는 곳에서 호출마다 마감까지 기다리지 않게 한다.
_RETRY_AFTER = datetime.timedelta(minutes=10)
# 캐시 파일 경로마다, 조회가 실패하거나 마감을 넘긴 뒤 다시 물어도 되는 시각이다. 같은 캐시를 쓰는 인스턴스끼리 억제를 함께 쓴다.
# 파일 캐시 없이 도는 인스턴스의 열쇠는 `None`이다. 인스턴스 락 안에서 읽고 쓴다(fork 재설정은 스레드가 하나뿐인 자식에서 락 없이
# 고친다). 다른 인스턴스와는 락이 달라 겹칠 수 있지만, 겹쳐도 어느 한쪽이 적은 결과가 남을 뿐이라 따로 락을 두지 않는다.
_RETRY_AT: dict[pathlib.Path | None, datetime.datetime] = {}
# API 요청의 User-Agent에 적어, API를 운영하는 쪽이 요청을 보낸 프로그램을 찾아볼 수 있게 한다.
_REPOSITORY_URL = "https://github.com/Nuung/MacWinUA"
# 응답이 여러 쪽으로 나뉘어 오면 이만큼까지만 따라간다. 2026-11-29에 잰 응답은 release 8개가 한 쪽에 다 들어 있었다.
_MAX_PAGES = 5
# 응답 본문은 한 쪽에 이 바이트 수까지만 읽는다. 2026-11-29에 잰 응답은 3 KiB쯤이었다.
_MAX_RESPONSE_BYTES = 1024 * 1024
# 캐시 디렉터리 안의 파일 이름과 그 파일의 형식 번호다. 형식을 바꾸면 번호를 올려 옛 파일을 읽지 않게 한다.
_CACHE_FILE_NAME = "chrome-stable-major.json"
_CACHE_SCHEMA = 1
# 캐시 파일은 이 바이트 수까지만 읽고, 넘으면 쓰지 않는다. 이 모듈이 쓰는 내용은 100바이트 안쪽이다.
_MAX_CACHE_BYTES = 4096
# 캐시 파일을 여는 방식이다. 링크는 따라가지 않고, FIFO처럼 열 때 멈출 수 있는 파일 앞에서도 기다리지 않는다.
# 두 플래그가 없는 운영체제(Windows)에서는 0이라 읽기 전용으로만 연다.
_CACHE_OPEN_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
# 오프라인 환경 변수를 켠 것으로 치는 값이다. 앞뒤 공백을 지우고 소문자로 바꿔 견준다.
_OFFLINE_WORDS = frozenset({"1", "true", "yes", "on"})


def _now() -> datetime.datetime:
    """지금 시각을 UTC로 돌려준다. 시험이 바꿔 끼울 수 있게 부를 때마다 모듈 전역에서 찾는다."""
    return datetime.datetime.now(datetime.UTC)


def package_version() -> str:
    """설치된 이 패키지의 버전을 돌려준다. 버전은 `pyproject.toml` 한 곳에만 적고 여기서는 설치 정보에서 읽는다.

    설치하지 않은 소스 트리처럼 설치 정보가 없으면 예외 없이 `0+unknown`을 돌려준다. 패키지 import가 실패하지 않게 한다.
    """
    try:
        return importlib.metadata.version("macwinua")
    except importlib.metadata.PackageNotFoundError:
        return "0+unknown"


def offline_from_env() -> bool:
    """환경 변수 `MACWINUA_OFFLINE`이 켜져 있으면 참이다. 코드를 고칠 수 없는 곳에서 네트워크와 파일 캐시를 끄는 스위치다.

    값이 `1`, `true`, `yes`, `on`이면 켜진 것이고 대소문자와 앞뒤 공백은 가리지 않는다. 그 밖의 값과 없는 변수는 꺼진 것이다.
    """
    return os.environ.get("MACWINUA_OFFLINE", "").strip().lower() in _OFFLINE_WORDS


def default_cache_dir(platform: str) -> pathlib.Path | None:
    """캐시 디렉터리를 받지 않았을 때 쓸, 운영체제의 관례에 맞는 사용자 캐시 디렉터리를 돌려준다.

    `platform`은 `sys.platform` 값이다. macOS는 `~/Library/Caches/macwinua`다.
    Windows는 `LOCALAPPDATA` 아래 `macwinua/Cache`이고, 그 변수가 없거나 절대 경로가 아니면 `~/AppData/Local`을 대신 쓴다.
    그 밖은 `XDG_CACHE_HOME` 아래 `macwinua`이고, 그 변수가 없거나 절대 경로가 아니면 `~/.cache`를 대신 쓴다.
    홈 디렉터리를 알아낼 수 없으면 예외 없이 `None`을 돌려준다. 그때는 파일 캐시를 쓰지 않는다.
    """
    try:
        if platform == "darwin":
            return pathlib.Path.home() / "Library" / "Caches" / "macwinua"
        if platform == "win32":
            local = pathlib.Path(os.environ.get("LOCALAPPDATA", ""))
            return (local if local.is_absolute() else pathlib.Path.home() / "AppData" / "Local") / "macwinua" / "Cache"
        # https://specifications.freedesktop.org/basedir-spec/latest/
        xdg = pathlib.Path(os.environ.get("XDG_CACHE_HOME", ""))
        return (xdg if xdg.is_absolute() else pathlib.Path.home() / ".cache") / "macwinua"
    except RuntimeError:
        return None


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    """API 응답이 리다이렉트여도 따라가지 않는다. 그 응답은 HTTP 오류로 올라와 조회 실패가 된다."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        """옮겨 갈 요청을 만들지 않는다."""
        return None


def _fetch_page(page_cursor: str) -> dict[str, Any]:
    """배포 중 release 응답의 한 쪽을 받아 온다. 다음 쪽 표를 주면 그 쪽을 묻는다."""
    url = API_BASE_URL + _RELEASES_QUERY
    if page_cursor:
        url += "&pageToken=" + urllib.parse.quote(page_cursor, safe="")
    request = urllib.request.Request(url, headers={"User-Agent": f"macwinua/{package_version()} (+{_REPOSITORY_URL})"})
    # 부를 때마다 새로 만들어, 그때의 프록시 환경 변수를 읽는다. 리다이렉트는 따라가지 않는다.
    opener = urllib.request.build_opener(_RefuseRedirect)
    try:
        response = opener.open(request, timeout=_SOCKET_TIMEOUT_SECONDS)
    except urllib.error.HTTPError as error:
        # HTTP 오류도 열린 응답을 쥐고 올라온다. 닫지 않으면 Python 3.14부터 가비지 수집 때 ResourceWarning이 난다.
        error.close()
        raise
    with response:
        # 상한보다 한 바이트 더 읽어 보아, 그만큼 읽히면 본문이 상한을 넘은 것이다.
        body = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(body) > _MAX_RESPONSE_BYTES:
        raise ValueError(f"API response body exceeds the {_MAX_RESPONSE_BYTES}-byte limit")
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError(f"API response is not a JSON object: {type(payload).__name__}")
    return payload


def fetch_serving_releases() -> list[_chrome.ServingRelease]:
    """Version History API에서 지금 배포 중인 win64 stable release를 받아 온다.

    응답에 다음 쪽 표가 있으면 따라가며 모으고, 다섯 쪽에서 멈춘다.
    연결이나 HTTP가 실패하면 `OSError`나 `http.client.HTTPException`을 낸다.
    응답이 너무 크거나 읽을 수 없으면 `ValueError`를, JSON이 너무 깊게 겹쳐 있으면 `RecursionError`를 낸다.
    """
    releases: list[_chrome.ServingRelease] = []
    page_cursor = ""
    for _ in range(_MAX_PAGES):
        payload = _fetch_page(page_cursor)
        entries = payload.get("releases")
        if not isinstance(entries, list):
            raise ValueError(f"API response field releases is not a list: {type(entries).__name__}")
        releases.extend(_chrome.ServingRelease.from_api(entry) for entry in entries)
        next_cursor = payload.get("nextPageToken")
        if not next_cursor:
            break
        if not isinstance(next_cursor, str):
            raise ValueError(f"API response field nextPageToken is not a string: {type(next_cursor).__name__}")
        page_cursor = next_cursor
    return releases


@dataclasses.dataclass(frozen=True, slots=True)
class _FetchedMajor:
    """API에서 얻은 다수 메이저와 그것을 얻은 시각. 캐시 파일에 적는 내용이다."""

    major: int
    fetched_at: datetime.datetime

    @classmethod
    def from_cache(cls, content: object) -> Self | None:
        """캐시 파일에서 꺼낸 JSON 값을 읽는다. 형식 번호가 다르거나 메이저나 시각의 모양이 틀리면 `None`이다.

        메이저가 1부터 9999까지의 범위 밖이어도 `None`이다.
        """
        if not isinstance(content, dict) or content.get("schema") != _CACHE_SCHEMA:
            return None
        major = content.get("major")
        fetched_at = content.get("fetched_at")
        # 불 값은 정수의 하위 타입이라 따로 거른다. 메이저는 API에서 받을 때와 같은 범위만 받는다.
        if isinstance(major, bool) or not isinstance(major, int) or major not in _chrome.PLAUSIBLE_MAJORS:
            return None
        if not isinstance(fetched_at, str):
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
    """캐시 파일을 한 번 읽어 돌려준다. 파일이 없거나, 읽을 수 없거나, 형식이 틀리면 예외 없이 `None`이다.

    일반 파일만 읽는다. 링크, 디렉터리, FIFO가 그 자리에 있거나 파일이 4 KiB를 넘어도 `None`이다.
    경로에 NUL이나 외톨이 대리 글자가 있어 열지 못해도 `None`이다.
    """
    try:
        descriptor = os.open(path, _CACHE_OPEN_FLAGS)
        try:
            regular = stat.S_ISREG(os.fstat(descriptor).st_mode)
            body = os.read(descriptor, _MAX_CACHE_BYTES + 1) if regular else b""
        finally:
            os.close(descriptor)
        if not regular or len(body) > _MAX_CACHE_BYTES:
            return None
        content = json.loads(body)
    except (OSError, ValueError, RecursionError):
        return None
    return _FetchedMajor.from_cache(content)


def _write_cache(path: pathlib.Path, fetched: _FetchedMajor) -> None:
    """캐시 파일을 통째로 바꿔 쓴다. 같은 디렉터리의 임시 파일에 다 쓴 뒤 이름을 바꿔 넣는다.

    디렉터리가 없으면 위 디렉터리까지 만들고, 캐시 디렉터리 자체는 사용자만 들어갈 수 있게(0700) 만든다.
    이름 바꾸기는 한 번에 일어나므로, 함께 읽는 다른 프로세스가 반쯤 쓰인 파일을 보지 않는다.
    쓰지 못하면 있던 파일을 그대로 두고, 예외 없이 까닭을 DEBUG 로그로 남긴다. 경로에 NUL이나 외톨이 대리 글자가 있어도 같다.
    """
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(fetched.to_cache(), file)
            os.replace(temporary, path)
        finally:
            # 이름을 바꿨으면 임시 파일은 이미 없다. 바꾸지 못했으면 여기서 치운다.
            pathlib.Path(temporary).unlink(missing_ok=True)
    # 경로에 NUL이나 외톨이 대리 글자가 있으면 운영체제에 넘기기 전에 `OSError`가 아니라 `ValueError`가 난다.
    # 외톨이 대리 글자는 그 하위 타입인 `UnicodeEncodeError`다.
    except (OSError, ValueError) as error:
        _LOGGER.debug("Could not write the cache file: %r", error)


@dataclasses.dataclass(slots=True)
class _Fetch:
    """뒤에서 도는 조회 하나. 끝나면 `done`이 켜지고, 메이저를 얻었으면 `fetched`에 담긴다.

    `cache_file`은 이 조회가 쓰는 캐시 파일의 경로이고 실패 억제의 열쇠다.
    기다리던 호출이 마감을 넘겨 돌아가면 `overdue`가 켜지고, 그때 이 조회가 억제를 직접 걸었으면 `suppressed_until`에
    그 억제의 다시 물어도 되는 시각이 담긴다.
    """

    cache_file: pathlib.Path | None
    done: threading.Event = dataclasses.field(default_factory=threading.Event)
    fetched: _FetchedMajor | None = None
    overdue: bool = False
    suppressed_until: datetime.datetime | None = None


class LiveMajorSource:
    """Version History API의 배포 비율로 오늘의 Chrome 메이저를 알려 주는 출처.

    얻은 메이저는 유효 기간 동안 기억해 두고 파일 캐시에도 적어, 그동안은 API에 다시 묻지 않는다.
    락과 조회 상태는 인스턴스마다 따로 가진다. 한 인스턴스가 API를 기다려도 다른 인스턴스는 막히지 않는다.
    조회가 실패하거나 마감을 넘긴 뒤의 억제만은 같은 캐시 파일을 쓰는 인스턴스끼리 함께 쓴다.
    """

    def __init__(self, cache_dir: pathlib.Path | None, cache_ttl: datetime.timedelta) -> None:
        """`cache_dir`는 캐시 파일을 둘 디렉터리다. `None`이면 운영체제의 기본 캐시 디렉터리를 쓴다.

        기본 디렉터리는 만들 때 정하지 않고 조회할 때마다 찾는다. 만들 때는 환경 변수도 파일도 건드리지 않는다.
        `cache_ttl`은 얻은 메이저를 다시 묻지 않고 쓰는 기간이다. 0이면 부를 때마다 API에 묻는다.
        """
        self._cache_dir = cache_dir
        self._cache_ttl = cache_ttl
        # 아래 상태는 호출하는 스레드와 조회 스레드가 함께 쓰므로 락을 쥐고 고친다. 다시 들어온 호출만 기억값을 락 없이 읽는다.
        # 락을 쥔 채로는 조회 스레드가 시작하기만 기다리고, 조회가 끝나기는 기다리지 않는다.
        # `Lock`이 아니라 `RLock`을 쓰는 까닭은 둘이다. `current_major`는 예외로 끝날 때 그 스레드에 남은 락을 푸는데, 쥐지 않은
        # 스레드가 풀려 하면 남의 락을 풀지 않고 `RuntimeError`를 내야 한다. 또 호출 안에서 fork한 자식이 그 호출로 돌아오면,
        # 그 호출이 쥔 락 구간 안에서 다시 들어온 호출이 같은 락을 다시 잡는다(`reset_after_fork`).
        self._lock = threading.RLock()
        # 스레드마다 `current_major` 안에 있는지 적는 표시다. 그 스레드만 읽고 쓰므로 락으로 지키지 않는다.
        self._entered = threading.local()
        self._memo: _FetchedMajor | None = None
        self._fetch: _Fetch | None = None
        _LIVE_SOURCES.add(self)

    def current_major(self) -> int | None:
        """지금 가장 많은 사용자가 받는 메이저를 돌려준다.

        기억해 둔 메이저의 유효 기간이 남았으면 그것을 돌려주고, 아니면 파일 캐시와 API에서 새로 얻는다.
        새로 얻는 일은 뒤에서 도는 조회 스레드가 하고, 호출은 마감까지만 기다린다.
        마감 안에 얻지 못하면 예외를 내지 않고 `None`을 돌려준다. 조회는 뒤에서 끝까지 가고 얻은 값은 다음 호출이 쓴다.
        마감을 넘긴 조회가 아직 도는 동안 오는 호출은 다시 기다리지 않고 바로 `None`을 돌려준다.
        조회가 실패하면 그 뒤 10분 동안은 유효 기간이 0이어도 다시 묻지 않고 `None`을 돌려준다.
        같은 캐시 파일을 쓰는 다른 인스턴스의 조회가 실패한 때에도 같다. 마감을 넘긴 조회도 그때부터 같은 억제를 걸고,
        그 조회가 늦게라도 성공하면 억제를 푼다.
        같은 스레드가 이 메서드 안에 있을 때 다시 들어온 호출(시그널 처리기 따위)은 락을 잡지도, 기다리지도, 조회를 띄우지도 않고,
        기억해 둔 메이저가 살아 있으면 그것을, 아니면 `None`을 바로 돌려준다. 락 구간 안이든 조회를 기다리는 중이든 같다.
        조회 스레드 안에서 부른 호출(그 스레드의 로그 처리기 따위)도 같다.
        """
        if getattr(self._entered, "inside", False):
            # 바깥 호출이 락을 쥐었거나 조회를 기다리는 중이다. 여기서 기다리면 조회가 끝나지 못하거나 마감을 헛되이 쓴다.
            # 기억값은 락 없이 읽는다. 속성 하나를 읽는 일이라 조회 스레드가 바꿔 끼우는 중에도 그 앞이나 뒤의 값 하나를 보고,
            # 그 값은 바뀌지 않는 `_FetchedMajor`라 반쯤 쓴 상태가 없다.
            memo = self._memo
            return memo.major if memo is not None and memo.is_fresh(_now(), self._cache_ttl) else None
        try:
            # 켜기 전후 어디서 예외(시그널 처리기의 `KeyboardInterrupt` 따위)가 나도 표시가 켜진 채 남지 않게, `try` 안에서 켠다.
            self._entered.inside = True
            start_error: RuntimeError | None = None
            with self._lock:
                now = _now()
                if self._memo is not None and self._memo.is_fresh(now, self._cache_ttl):
                    return self._memo.major
                # 이미 도는 조회가 있으면 새로 띄우지 않고 그 조회를 함께 기다린다.
                if self._fetch is None:
                    try:
                        self._start_fetch_locked(now)
                    except RuntimeError as error:
                        start_error = error
                fetch = None if self._fetch is None or self._fetch.overdue else self._fetch
            if start_error is not None:
                # 스레드를 더 만들 수 없는 프로세스이거나 인터프리터가 끝나는 중이다.
                # 로그 처리기가 다른 스레드에 이 출처를 부르게 하고 기다려도 그 스레드가 락에 막히지 않게, 락을 놓은 뒤에 남긴다.
                _LOGGER.debug("Could not start the fetch thread, falling back to the schedule estimate: %r", start_error)
            if fetch is None:
                return None
            if not fetch.done.wait(_FETCH_DEADLINE_SECONDS):
                self._mark_overdue(fetch)
                _LOGGER.debug(
                    "Version History API did not answer within the %s-second deadline, falling back to the schedule estimate",
                    _FETCH_DEADLINE_SECONDS,
                )
                return None
            return None if fetch.fetched is None else fetch.fetched.major
        except BaseException:
            # Python 3.14는 `with`가 락을 얻은 바로 뒤에 시그널 처리기가 예외를 내면 `__exit__`을 부르지 않아, 락이 이 스레드에
            # 남는다(CPython gh-148874). 그 예외는 늘 여기까지 나오므로, 예외로 끝날 때만 남은 락을 풀고 예외를 그대로 낸다.
            # 정상으로 끝나는 호출은 풀지 않아, 같은 스레드의 바깥 호출이 쥔 락(fork 뒤 그 호출로 돌아온 자식)을 건드리지 않는다.
            # 쥐지 않은 스레드가 풀면 `RLock`은 남의 락을 풀지 않고 `RuntimeError`를 낸다. `contextlib.suppress`를 쓰지 않는 것은,
            # 그 호출 뒤 푸는 줄에 닿기 전에 시그널 처리기가 또 돌 수 있어서다.
            try:
                self._lock.release()
            except RuntimeError:
                pass
            raise
        finally:
            self._entered.inside = False

    def _mark_overdue(self, fetch: _Fetch) -> None:
        """`current_major`가 마감까지 기다려도 그 조회가 끝나지 않았을 때 부른다. 그 조회를 마감 넘김으로 적고 억제를 건다.

        `current_major`의 `try` 안에서만 부른다. 여기서 예외로 락이 남으면 그 예외 처리가 푼다.
        끝나지 않는 조회 앞에서 같은 캐시를 쓰는 새 인스턴스마다 기다리고 스레드를 더 띄우지 않게 한다.
        시간 초과로 깬 뒤 락을 잡기 전에 그 조회가 끝났으면 걸지 않는다. 성공이 푼 억제를 다시 걸지 않게 한다.
        앞선 실패가 건 억제가 아직 살아 있으면 덮지 않는다. 이미 지난 항목만 남았으면 이 조회가 새로 건다.
        """
        with self._lock:
            fetch.overdue = True
            now = _now()
            retry_at = _RETRY_AT.get(fetch.cache_file)
            if self._fetch is fetch and (retry_at is None or retry_at <= now):
                fetch.suppressed_until = _RETRY_AT[fetch.cache_file] = now + _RETRY_AFTER

    def _start_fetch_locked(self, now: datetime.datetime) -> None:
        """락을 쥔 채로 부른다. 조회 스레드를 띄우고 그 조회를 진행 중으로 적는다. 실패 억제 중이면 띄우지 않는다.

        스레드를 띄운 뒤에 진행 중으로 적는다. 띄우는 도중 예외(`RuntimeError`, `KeyboardInterrupt`)가 나면 적지 않고
        그대로 낸다. 조회 스레드는 이 락을 얻어야 끝낼 수 있으므로 띄운 뒤에 적어도 늦지 않는다.
        """
        cache_file = self._cache_file()
        retry_at = _RETRY_AT.get(cache_file)
        if retry_at is not None and now < retry_at:
            return
        fetch = _Fetch(cache_file)
        thread = threading.Thread(target=self._run_fetch, args=(fetch, now), name=_FETCH_THREAD_NAME, daemon=True)
        thread.start()
        self._fetch = fetch

    def _cache_file(self) -> pathlib.Path | None:
        """캐시 파일의 경로를 돌려준다. 디렉터리를 받지 않았으면 운영체제의 기본 캐시 디렉터리 아래이고, 그것도 모르면 `None`이다.

        환경 변수와 홈 디렉터리만 읽고 파일 시스템에는 닿지 않는다.
        """
        cache_dir = default_cache_dir(sys.platform) if self._cache_dir is None else self._cache_dir
        return None if cache_dir is None else cache_dir / _CACHE_FILE_NAME

    def _run_fetch(self, fetch: _Fetch, now: datetime.datetime) -> None:
        """조회 스레드가 하는 일이다. 메이저를 얻어 기억해 두고, 조회가 끝났음을 기다리는 호출에 알린다.

        얻지 못했으면 같은 캐시 파일을 쓰는 인스턴스가 한동안 다시 묻지 않게 다음에 물을 시각을 적어 두고, 얻었으면 지운다.
        어떤 오류가 나도 스레드 밖으로 내보내지 않고, 진행 중 표시를 지워 다음 호출이 이 조회를 기다리지 않게 한다.
        """
        # 이 스레드에서 도는 로그 처리기가 같은 출처를 부르면, 다시 들어온 호출처럼 바로 답하게 한다. 그 호출이 이 조회를
        # 기다리면 조회가 마감을 넘겨 기다리던 호출이 일정 추정으로 돌아간다. 이 스레드는 이 조회만 하고 끝나므로 끄지 않는다.
        self._entered.inside = True
        try:
            fetch.fetched = self._load(now, fetch.cache_file)
        except Exception as error:
            # 예상한 실패는 안에서 이미 걸렀다. 여기서 놓치면 스레드가 죽으면서 오류를 stderr에 찍는다.
            _LOGGER.debug("Unexpected error while fetching the major: %r", error)
        finally:
            with self._lock:
                if fetch.fetched is None:
                    _RETRY_AT[fetch.cache_file] = _now() + _RETRY_AFTER
                else:
                    self._memo = fetch.fetched
                    _RETRY_AT.pop(fetch.cache_file, None)
                self._fetch = None
            fetch.done.set()

    def _load(self, now: datetime.datetime, cache_file: pathlib.Path | None) -> _FetchedMajor | None:
        """유효 기간이 남은 파일 캐시가 있으면 그것을, 없으면 API에 물어 얻은 메이저를 돌려준다. 파일은 한 번만 읽는다.

        캐시 파일의 경로가 `None`이면 파일 캐시 없이 API에만 묻는다.
        API에서 얻은 메이저는 파일 캐시에 적는다. API에 닿지 못하거나 응답을 읽을 수 없으면 까닭을 DEBUG 로그로 남기고
        `None`을 돌려준다. 응답은 읽었지만 다수 메이저를 정할 수 없을 때도 같다. 정한 메이저도 DEBUG 로그로 남긴다.
        """
        if cache_file is not None:
            cached = _read_cache(cache_file)
            if cached is not None and cached.is_fresh(now, self._cache_ttl):
                return cached
        try:
            releases = fetch_serving_releases()
        except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
            _LOGGER.debug("Could not fetch serving releases from the Version History API: %r", error)
            return None
        major = _chrome.dominant_major(releases)
        if major is None:
            _LOGGER.debug(
                "No dominant major in the API response, falling back to the schedule estimate: release count %d",
                len(releases),
            )
            return None
        _LOGGER.debug("Dominant major from the Version History API rollout fractions is %d", major)
        fetched = _FetchedMajor(major, now)
        if cache_file is not None:
            _write_cache(cache_file, fetched)
        return fetched

    def reset_after_fork(self) -> None:
        """fork로 생긴 자식 프로세스에서 락과 호출 안 표시를 새로 만들고 진행 중 표시를 지운다. 기억해 둔 메이저는 그대로 둔다.

        fork를 부른 스레드가 이 출처의 호출 안에 있었으면 그 표시가 자식의 주 스레드에 이어진다. 그 호출에서 돌아오지 않는
        자식(시그널 처리기 안에서 fork해 워커로 도는 경우 따위)도 이 출처를 쓸 수 있게 표시를 새로 만든다.
        그 대신 자식이 그 호출로 돌아오면, 그 호출 안에서 다시 들어온 호출은 다시 들어온 호출로 가려지지 않고 처음 부른 호출처럼
        돈다. 바깥 호출이 락 구간 안에 있을 때 다시 들어오면, 그 호출이 띄운 조회는 바깥 호출이 쥔 락을 기다리므로
        그 호출은 마감까지 기다린 뒤 일정 추정을 낼 수 있다.
        진행 중이던 조회가 마감을 넘겨 건 억제가 그 시각 그대로 남아 있으면 그 억제도 지운다.
        자식에는 그 조회가 없어 성공으로 풀리지 않는다. 조회가 실패해 걸린 억제는 그대로 물려받는다.
        다른 인스턴스의 실패가 그 조회의 억제를 덮어쓴 것이어도 같다.
        """
        self._lock = threading.RLock()
        self._entered = threading.local()
        fetch = self._fetch
        if fetch is not None and fetch.suppressed_until is not None:
            if _RETRY_AT.get(fetch.cache_file) == fetch.suppressed_until:
                _RETRY_AT.pop(fetch.cache_file)
        self._fetch = None


# 살아 있는 출처들이다. 약한 참조로 들고 있어 출처가 버려지는 것을 막지 않는다.
_LIVE_SOURCES: weakref.WeakSet[LiveMajorSource] = weakref.WeakSet()


def _reset_after_fork() -> None:
    """fork로 생긴 자식 프로세스에서 살아 있는 출처마다 락과 조회 상태를 다시 만든다.

    fork는 부른 스레드만 자식으로 옮긴다. 조회 스레드는 자식에 없는데 그 스레드가 쥔 락과 진행 중 표시는 그대로
    복제되어, 그대로 두면 자식의 호출이 풀리지 않을 락이나 끝나지 않을 조회를 기다리게 된다.
    """
    for source in list(_LIVE_SOURCES):
        source.reset_after_fork()


# fork가 없는 운영체제(Windows)에는 이 함수도 없다.
if hasattr(os, "register_at_fork"):  # pragma: no branch
    os.register_at_fork(after_in_child=_reset_after_fork)
