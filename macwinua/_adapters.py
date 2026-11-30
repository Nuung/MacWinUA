"""Reach outside the package: ask the Version History API which Chrome releases are serving and record the result in a file cache.

A background thread asks the API. The caller waits only until a fixed deadline.
"""

import dataclasses
import datetime
import http.client
import importlib.metadata
import json
import logging
import os
import pathlib
import re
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
# Attach a handler that does nothing, so library logs do not leak to stderr when the user has not configured logging.
_LOGGER.addHandler(logging.NullHandler())
# Looked up in the module globals on every call so tests can point it at a fake server.
API_BASE_URL = "https://versionhistory.googleapis.com"
# Ask only for win64 stable releases whose rollout has not ended. Desktop stable rolls out at the same time and fraction on every
# platform, and the Windows UA the library emits says `Win64; x64`, so the query uses win64 instead of win.
# https://developer.chrome.com/docs/web-platform/versionhistory/reference
_RELEASES_QUERY = "/v1/chrome/platforms/win64/channels/stable/versions/all/releases?filter=endtime=none&pageSize=100"
# Connecting and reading each give up after this many seconds.
_SOCKET_TIMEOUT_SECONDS = 2.0
# Seconds a call asking for the major waits for the fetch. Past that, the fetch continues in the
# background and the call falls back to the schedule estimate. The socket timeout does not cover
# the name lookup before connecting, so this deadline bounds the caller's wait on its own.
_FETCH_DEADLINE_SECONDS = 2.0
_FETCH_THREAD_NAME = "macwinua-fetch"
# After a failed fetch, do not ask the API again for this long. Without a network, calls then do not each wait for the deadline.
_RETRY_AFTER = datetime.timedelta(minutes=10)
# Retry time per cache file path, after a fetch fails or is overdue. Instances that use the same cache share the backoff.
# The key for an instance without a file cache is `None`. Read and written under the instance lock (the fork reset changes it
# without a lock, in a child that has only one thread). Instances have different locks and may overlap, but an overlap only leaves
# the value one of them wrote, so there is no separate lock.
_RETRY_AT: dict[pathlib.Path | None, datetime.datetime] = {}
# Written into the User-Agent of API requests so the API operator can look up the program that sent them.
_REPOSITORY_URL = "https://github.com/Nuung/MacWinUA"
# When a response comes in several pages, follow at most this many.
# The response measured on 2026-11-29 had all 8 releases on one page.
_MAX_PAGES = 5
# Read at most this many bytes of response body per page. The response measured on 2026-11-29 was about 3 KiB.
_MAX_RESPONSE_BYTES = 1024 * 1024
# Refuse a response whose JSON nests deeper than this. The response measured on 2026-11-29 nests 6 levels.
# On Python 3.12 and 3.13 the JSON parser recurses once per level in C. A body nested several thousand levels deep fits under the
# size limit and overflows a 1 MiB thread stack (the size in Python's official Alpine images), which kills the whole process.
_MAX_JSON_DEPTH = 32
# A bracket or the quote that opens a string. Then the rest of a string after its opening quote, through its closing quote.
# The quantifiers are possessive: the engine keeps no backtracking state per escape, which on a 1 MiB string took about 80 MB.
_JSON_DEPTH_MARK = re.compile(r'[\[\]{}"]')
_JSON_STRING_REST = re.compile(r'[^"\\]*+(?:\\.[^"\\]*+)*+"', re.DOTALL)
# File name inside the cache directory and the file's schema number.
# Raise the number when the format changes so old files are not read.
_CACHE_FILE_NAME = "chrome-stable-major.json"
_CACHE_SCHEMA = 1
# Read at most this many bytes of the cache file, and ignore a larger file. What this module writes is under 100 bytes.
_MAX_CACHE_BYTES = 4096
# Flags for opening the cache file. Do not follow links, and do not wait on a file that can block on open, such as a FIFO.
# On an operating system without these two flags (Windows) they are 0, and the open is plain read-only.
_CACHE_OPEN_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
# Values that turn the offline environment variable on. The value is
# compared after stripping surrounding whitespace and lowercasing.
_OFFLINE_WORDS = frozenset({"1", "true", "yes", "on"})


def _now() -> datetime.datetime:
    """Return the current time in UTC. Callers look it up in the module globals each time so tests can replace it."""
    return datetime.datetime.now(datetime.UTC)


def package_version() -> str:
    """Return the installed version of this package. The version lives only in `pyproject.toml`; this reads the install metadata.

    Without install metadata (an uninstalled source tree, for example) return
    `0+unknown` instead of raising, so importing the package does not fail.
    """
    try:
        return importlib.metadata.version("macwinua")
    except importlib.metadata.PackageNotFoundError:
        return "0+unknown"


def offline_from_env() -> bool:
    """Return true when `MACWINUA_OFFLINE` is on. It turns off the network and the file cache without code changes.

    The values `1`, `true`, `yes`, and `on` mean on, ignoring case and
    surrounding whitespace. Any other value, or an unset variable, means off.
    """
    return os.environ.get("MACWINUA_OFFLINE", "").strip().lower() in _OFFLINE_WORDS


def default_cache_dir(platform: str) -> pathlib.Path | None:
    """Return the user cache directory that follows the operating system's convention, for use when no cache directory is given.

    `platform` is a `sys.platform` value. On macOS it is `~/Library/Caches/macwinua`.
    On Windows it is `macwinua/Cache` under `LOCALAPPDATA`, or under
    `~/AppData/Local` when that variable is unset or not absolute.
    Elsewhere it is `macwinua` under `XDG_CACHE_HOME`, or under `~/.cache` when that variable is unset or not absolute.
    When the home directory cannot be determined, return `None` without raising. The file cache is then not used.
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
    """Refuse to follow a redirect in an API response. The response surfaces as an HTTP error and the fetch fails."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def _fetch_page(page_cursor: str) -> dict[str, Any]:
    """Fetch one page of the serving-releases response. Given a next-page token, ask for that page."""
    url = API_BASE_URL + _RELEASES_QUERY
    if page_cursor:
        url += "&pageToken=" + urllib.parse.quote(page_cursor, safe="")
    request = urllib.request.Request(url, headers={"User-Agent": f"macwinua/{package_version()} (+{_REPOSITORY_URL})"})
    # Built on every call so it reads the proxy environment variables of that moment. It does not follow redirects.
    opener = urllib.request.build_opener(_RefuseRedirect)
    try:
        response = opener.open(request, timeout=_SOCKET_TIMEOUT_SECONDS)
    except urllib.error.HTTPError as error:
        # An HTTP error also carries the open response. Unless it is closed,
        # Python 3.14 and later emit a ResourceWarning at garbage collection.
        error.close()
        raise
    with response:
        # Read one byte past the limit. If that many bytes arrive, the body exceeds the limit.
        body = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(body) > _MAX_RESPONSE_BYTES:
        raise ValueError(f"API response body exceeds the {_MAX_RESPONSE_BYTES}-byte limit")
    payload = _parse_json(body)
    if not isinstance(payload, dict):
        raise ValueError(f"API response is not a JSON object: {type(payload).__name__}")
    return payload


def _parse_json(body: bytes) -> object:
    """Parse a UTF-8 JSON response body. Raise `ValueError` when it is not UTF-8, not JSON, or nested deeper than the limit.

    The depth is counted before parsing, on the same text the parser reads, and brackets inside strings do not count.
    A leading byte order mark is dropped, as `json.loads` drops it from UTF-8 bytes.
    """
    text = body.decode("utf-8-sig")
    depth = 0
    position = 0
    while (mark := _JSON_DEPTH_MARK.search(text, position)) is not None:
        if mark[0] == '"':
            rest = _JSON_STRING_REST.match(text, mark.end())
            if rest is None:
                # The string never closes, so the parser stops there with an error before it nests any deeper.
                break
            position = rest.end()
            continue
        depth += 1 if mark[0] in "[{" else -1
        if depth > _MAX_JSON_DEPTH:
            raise ValueError(f"API response is nested deeper than {_MAX_JSON_DEPTH} levels")
        position = mark.end()
    return json.loads(text)


def fetch_serving_releases() -> list[_chrome.ServingRelease]:
    """Fetch the win64 stable releases now serving from the Version History API.

    When the response has a next-page token, follow it and collect the releases, stopping after five pages.
    Raise `OSError` or `http.client.HTTPException` when the connection or HTTP fails.
    Raise `ValueError` when the response is too large, nested too deeply, or unreadable.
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
    """Dominant major from the API and the time it was fetched. This is what the cache file holds."""

    major: int
    fetched_at: datetime.datetime

    @classmethod
    def from_cache(cls, content: object) -> Self | None:
        """Read a JSON value from the cache file. Return `None` for another schema number or a malformed major or time.

        Also return `None` when the major is outside the range 1 to 9999.
        """
        if not isinstance(content, dict) or content.get("schema") != _CACHE_SCHEMA:
            return None
        major = content.get("major")
        fetched_at = content.get("fetched_at")
        # A bool is a subtype of int, so reject it separately. Accept only the same major range as for API values.
        if isinstance(major, bool) or not isinstance(major, int) or major not in _chrome.PLAUSIBLE_MAJORS:
            return None
        if not isinstance(fetched_at, str):
            return None
        try:
            moment = datetime.datetime.fromisoformat(fetched_at)
        except ValueError:
            return None
        # A time without a time zone cannot be compared with the current time.
        return None if moment.tzinfo is None else cls(major, moment)

    def is_fresh(self, now: datetime.datetime, ttl: datetime.timedelta) -> bool:
        """Return true while the TTL since the fetch has not run out. A zero TTL or a fetch time in the future gives false."""
        return datetime.timedelta(0) <= now - self.fetched_at < ttl

    def to_cache(self) -> dict[str, Any]:
        """Return the JSON value to write to the cache file. The time is a UTC ISO 8601 string."""
        return {"schema": _CACHE_SCHEMA, "major": self.major, "fetched_at": self.fetched_at.isoformat()}


def _read_cache(path: pathlib.Path) -> _FetchedMajor | None:
    """Read the cache file once. Return `None`, without raising, when the file is missing, unreadable, or malformed.

    Read only a regular file. Also return `None` when a link, directory, or FIFO is in its place, or when the file exceeds 4 KiB.
    Also return `None` when the path has a NUL or a lone surrogate and cannot be opened.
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
    """Replace the whole cache file. Write a temporary file in the same directory in full, then rename it into place.

    Create a missing directory along with its parents, and make the cache directory itself accessible only to the user (0700).
    The rename is atomic, so another process reading at the same time never sees a half-written file.
    On a write failure, leave the existing file as it was and log the reason at DEBUG
    without raising. The same holds when the path has a NUL or a lone surrogate.
    """
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(fetched.to_cache(), file)
            os.replace(temporary, path)
        finally:
            # After a successful rename the temporary file is already gone. Otherwise remove it here.
            pathlib.Path(temporary).unlink(missing_ok=True)
    # A path with a NUL or a lone surrogate raises `ValueError` (instead of `OSError`) before it reaches the operating system.
    # A lone surrogate raises its subtype `UnicodeEncodeError`.
    except (OSError, ValueError) as error:
        _LOGGER.debug("Could not write the cache file: %r", error)


@dataclasses.dataclass(slots=True, eq=False)
class _Fetch:
    """One background fetch. When it ends, `done` is set, and a fetched major is stored in `fetched`.

    `cache_file` is the path of the cache file this fetch uses, and the key of the backoff. `thread` is the thread that runs it.
    When the waiting call passes the deadline and returns, `overdue` is set. If this fetch then started the backoff itself,
    `suppressed_until` holds the retry time of that backoff.
    Fetches compare by identity, so a set can hold them.
    """

    cache_file: pathlib.Path | None
    done: threading.Event = dataclasses.field(default_factory=threading.Event)
    fetched: _FetchedMajor | None = None
    overdue: bool = False
    suppressed_until: datetime.datetime | None = None
    thread: threading.Thread | None = None


# Overdue fetches that are still running, per cache file path. While one runs, no instance using that cache file starts another
# fetch, even after the backoff has ended. A peer that sends a byte every second never trips the socket timeout and can keep a
# fetch running for weeks, and otherwise every 10 minutes each new instance would leave one more thread stuck that way.
# A fetch is added under the lock of the instance that started it and removed when it ends. Instances with different locks touch
# the same set, but each add or remove is a single call that sees the set whole. The fork reset clears it, because the child has
# none of these threads. Only a fetch whose thread is alive counts: a child forked between the check and the add in
# `_mark_overdue` adds a fetch that no thread there will ever remove.
_OVERDUE_RUNNING: dict[pathlib.Path | None, set[_Fetch]] = {}


class LiveMajorSource:
    """Source that reports today's Chrome major from the rollout fractions of the Version History API.

    It keeps a fetched major as a memo for the TTL and also writes it
    to the file cache, so it does not ask the API again meanwhile.
    Each instance has its own lock and fetch state. One instance waiting on the API does not block another.
    Only the backoff after a failed or overdue fetch is shared, by instances that use the same cache file. While an overdue fetch
    is still running, that backoff does not end.
    """

    def __init__(self, cache_dir: pathlib.Path | None, cache_ttl: datetime.timedelta) -> None:
        """Create a source whose cache file goes in `cache_dir`, or in the operating system's default cache directory if `None`.

        The default directory is not resolved at construction; each fetch
        looks it up. Construction touches no environment variable and no file.
        `cache_ttl` is how long a fetched major is used without asking again. With 0, every call asks the API.
        """
        self._cache_dir = cache_dir
        self._cache_ttl = cache_ttl
        # Calling threads and the fetch thread share the state below, so change it only
        # while holding the lock. Only a reentrant call reads the memo without the lock.
        # While holding the lock, wait only for the fetch thread to start, never for the fetch to finish.
        # There are two reasons for `RLock` instead of `Lock`. When `current_major` ends with an exception it releases a lock left
        # on its thread, and a release from a thread that does not hold the lock must raise `RuntimeError` instead of releasing
        # the lock of another thread. Also, when a child forked inside a call returns to that call, a reentrant call inside the
        # locked section of that call takes the same lock again (`reset_after_fork`).
        self._lock = threading.RLock()
        # Per-thread reentry mark that records whether the thread is inside `current_major`. Only that thread reads and writes it,
        # so the lock does not guard it.
        self._entered = threading.local()
        self._memo: _FetchedMajor | None = None
        self._fetch: _Fetch | None = None
        _LIVE_SOURCES.add(self)

    def current_major(self) -> int | None:
        """Return the major that most users receive now.

        Return the remembered major while its TTL lasts. Otherwise fetch a new one from the file cache and the API.
        The background fetch thread does the fetching, and the call waits only until the deadline.
        When no major arrives within the deadline, return `None` without raising. The fetch runs to the end in the background, and
        the next call uses its result.
        A call that arrives while an overdue fetch is still running returns `None` at once without waiting again.
        After a failed fetch, return `None` for the next 10 minutes without asking again, even when the TTL is 0.
        The same holds when the fetch of another instance using the same cache file failed. An overdue fetch also starts the same
        backoff from that moment, keeps it from ending while the fetch still runs, and lifts the backoff if it succeeds late.
        A reentrant call while the same thread is inside this method (from a signal handler, for example) takes no lock, does not
        wait, and starts no fetch. It returns the remembered major at once while that is fresh, and `None` otherwise. This holds
        both inside the locked section and while waiting for the fetch.
        The same holds for a call made inside the fetch thread (from a log handler on that thread, for example).
        """
        if getattr(self._entered, "inside", False):
            # The outer call holds the lock or is waiting for the fetch. Waiting
            # here would keep the fetch from finishing or waste the deadline.
            # Read the memo without the lock. Reading one attribute sees one value, the one before or the one after, even while
            # the fetch thread swaps it, and that value is an immutable `_FetchedMajor` with no half-written state.
            memo = self._memo
            return memo.major if memo is not None and memo.is_fresh(_now(), self._cache_ttl) else None
        try:
            # Set the mark inside `try`, so it is not left set when an exception (such as `KeyboardInterrupt` from a signal
            # handler) occurs anywhere before or after setting it.
            self._entered.inside = True
            start_error: RuntimeError | None = None
            with self._lock:
                now = _now()
                if self._memo is not None and self._memo.is_fresh(now, self._cache_ttl):
                    return self._memo.major
                # When a fetch is already running, wait on it too instead of starting another.
                if self._fetch is None:
                    try:
                        self._start_fetch_locked(now)
                    except RuntimeError as error:
                        start_error = error
                fetch = None if self._fetch is None or self._fetch.overdue else self._fetch
            if start_error is not None:
                # The process cannot create more threads, or the interpreter is shutting down.
                # Log after releasing the lock: a log handler may have another thread call
                # this source and wait for it, and that thread must not block on the lock.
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
            # In Python 3.14, when a signal handler raises right after `with` acquires the lock, `__exit__` is not called and the
            # lock stays held by this thread (CPython gh-148874). That exception always reaches this point, so release the
            # leftover lock only when the call ends with an exception, then re-raise the exception as is.
            # A call that ends normally does not release, so it leaves alone a lock held by an outer call on the same thread (in a
            # forked child that returned to that call).
            # When a thread that does not hold the lock releases it, `RLock` raises `RuntimeError`
            # instead of releasing the lock of another thread. `contextlib.suppress` is not used, because
            # a signal handler could run again after that call and before the line that releases.
            try:
                self._lock.release()
            except RuntimeError:
                pass
            raise
        finally:
            self._entered.inside = False

    def _mark_overdue(self, fetch: _Fetch) -> None:
        """Mark the fetch overdue and start the backoff. `current_major` calls this when the fetch outlasts the deadline.

        Called only inside the `try` of `current_major`. If an exception
        here leaves the lock held, that exception handling releases it.
        This keeps each new instance using the same cache from waiting on a fetch that never ends and from starting more threads.
        Record the fetch among the overdue fetches still running, so no new fetch starts after the backoff while it runs.
        If the fetch finished after the timed-out wait woke and before the lock was taken, do not record it and do not start the
        backoff, so a backoff that the success lifted is not started again.
        Do not overwrite a backoff from an earlier failure while it is still
        live. If only an expired entry remains, this fetch starts a new one.
        """
        with self._lock:
            fetch.overdue = True
            now = _now()
            retry_at = _RETRY_AT.get(fetch.cache_file)
            if self._fetch is fetch:
                _OVERDUE_RUNNING.setdefault(fetch.cache_file, set()).add(fetch)
                if retry_at is None or retry_at <= now:
                    fetch.suppressed_until = _RETRY_AT[fetch.cache_file] = now + _RETRY_AFTER

    def _start_fetch_locked(self, now: datetime.datetime) -> None:
        """Start the fetch thread and set the in-flight marker. Call with the lock held. During a backoff, start nothing.

        While an overdue fetch on the same cache file still runs, start nothing either, even after the backoff has ended.
        Set the in-flight marker after starting the thread. If starting raises (`RuntimeError`,
        `KeyboardInterrupt`), set nothing and let the exception propagate. The fetch thread must
        take this lock before it can finish, so setting the marker after the start is not too late.
        """
        cache_file = self._cache_file()
        # Copy the set with its own method. On a build without the GIL, iterating it while another instance adds or removes a
        # fetch raises `RuntimeError`, which the caller would take for a thread that cannot start.
        overdue = _OVERDUE_RUNNING.get(cache_file, set()).copy()
        # Decide on the overdue fetches before reading the backoff. A failing fetch writes its backoff before it leaves the
        # record, and its thread is alive until after both, so a fetch that is gone or ended here has already written it.
        stalled = any(stuck.thread and stuck.thread.is_alive() for stuck in overdue)
        retry_at = _RETRY_AT.get(cache_file)
        if stalled or (retry_at is not None and now < retry_at):
            return
        fetch = _Fetch(cache_file)
        fetch.thread = threading.Thread(target=self._run_fetch, args=(fetch, now), name=_FETCH_THREAD_NAME, daemon=True)
        fetch.thread.start()
        self._fetch = fetch

    def _cache_file(self) -> pathlib.Path | None:
        """Return the cache file path, under the operating system's default cache directory when no directory was given.

        Return `None` when that default is unknown too. Read only environment
        variables and the home directory, without touching the file system.
        """
        cache_dir = default_cache_dir(sys.platform) if self._cache_dir is None else self._cache_dir
        return None if cache_dir is None else cache_dir / _CACHE_FILE_NAME

    def _run_fetch(self, fetch: _Fetch, now: datetime.datetime) -> None:
        """Run the fetch thread: fetch the major, keep it as the memo, and tell the waiting calls that the fetch ended.

        On failure, record the retry time so instances using the same
        cache file do not ask again for a while. On success, clear it.
        No error escapes the thread. Clear the in-flight marker so the next call does not wait on this fetch, and remove the fetch
        from the overdue fetches still running.
        """
        # When a log handler running on this thread calls the same source, make it answer at once like a reentrant call. If that
        # call waited on this fetch, the fetch would become overdue and the waiting call would fall back to the schedule estimate.
        # This thread ends after this one fetch, so the mark is never cleared.
        self._entered.inside = True
        try:
            fetch.fetched = self._load(now, fetch.cache_file)
        except Exception as error:
            # Expected failures are already handled inside. Anything missed
            # here would kill the thread and print the error to stderr.
            _LOGGER.debug("Unexpected error while fetching the major: %r", error)
        finally:
            with self._lock:
                if fetch.fetched is None:
                    _RETRY_AT[fetch.cache_file] = _now() + _RETRY_AFTER
                else:
                    self._memo = fetch.fetched
                    _RETRY_AT.pop(fetch.cache_file, None)
                self._fetch = None
                _OVERDUE_RUNNING.get(fetch.cache_file, set()).discard(fetch)
            fetch.done.set()

    def _load(self, now: datetime.datetime, cache_file: pathlib.Path | None) -> _FetchedMajor | None:
        """Return the fresh file cache entry if there is one, else the major fetched from the API. Read the file only once.

        When the cache file path is `None`, skip the file cache and ask only the API.
        Write a major fetched from the API to the file cache. When the API is unreachable or the
        response is unreadable, log the reason at DEBUG and return `None`. The same holds when the
        response was read but yields no dominant major. The chosen major is also logged at DEBUG.
        """
        if cache_file is not None:
            cached = _read_cache(cache_file)
            if cached is not None and cached.is_fresh(now, self._cache_ttl):
                return cached
        try:
            releases = fetch_serving_releases()
        except (OSError, http.client.HTTPException, ValueError) as error:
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
        """In a forked child, recreate the lock and the reentry mark and clear the in-flight marker. Keep the remembered major.

        If the thread that called fork was inside a call to this source, its mark carries over to the main thread of the child.
        Recreate the mark so that a child that never returns from that call (one that forks inside a signal handler and runs as a
        worker, for example) can still use this source.
        In exchange, when the child does return to that call, a reentrant call inside it is not detected as reentrant and runs
        like a first call. If it reenters while the outer call is in the locked section, the fetch it starts waits for the lock
        that the outer call holds, so that call can wait until the deadline and then give the schedule estimate.
        Also clear the backoff that the in-flight fetch started when it became overdue, if that backoff is still there with the
        same time. The child does not have that fetch, so no success would lift it. A backoff from a failed fetch is inherited as
        is. This also holds when the failure of another instance overwrote the backoff of that fetch.
        """
        self._lock = threading.RLock()
        self._entered = threading.local()
        fetch = self._fetch
        if fetch is not None and fetch.suppressed_until is not None:
            if _RETRY_AT.get(fetch.cache_file) == fetch.suppressed_until:
                _RETRY_AT.pop(fetch.cache_file)
        self._fetch = None


# Live sources. They are held by weak reference, so this set does not keep a discarded source alive.
_LIVE_SOURCES: weakref.WeakSet[LiveMajorSource] = weakref.WeakSet()


def _reset_after_fork() -> None:
    """Recreate the lock and fetch state of every live source, in a child process created by fork.

    A fork copies only the calling thread into the child. The fetch thread is absent in the
    child, yet the lock it holds and the in-flight marker are copied as is. Left alone,
    calls in the child would wait for a lock nobody releases or a fetch that never ends.
    For the same reason, forget the overdue fetches still running in the parent, or the child would never fetch again.
    """
    _OVERDUE_RUNNING.clear()
    for source in list(_LIVE_SOURCES):
        source.reset_after_fork()


# Operating systems without fork (Windows) do not have this function either.
if hasattr(os, "register_at_fork"):  # pragma: no branch
    os.register_at_fork(after_in_child=_reset_after_fork)
