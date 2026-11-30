"""Fixtures that apply the network guard to every test, plus fixtures requested by online-path tests."""

import gc
import pathlib
from collections.abc import Iterator

import pytest

from macwinua import _adapters
from tests._support import GATE_TIMEOUT_SECONDS, FakeVersionHistoryApi, guard_network, join_fetch_threads


@pytest.fixture(autouse=True)
def offline_guard(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Run every test with the offline variable set and no proxy, and block non-loopback connects and name lookups.

    Blocked attempts are recorded. If any remain when the test ends, the test fails, so an error swallowed by the code under test
    still shows up.
    A test that triggers the network guard on purpose receives the list, checks it, and clears it.
    Tests marked `live` need the real network, so nothing is installed for them.
    """
    blocked: list[str] = []
    if request.node.get_closest_marker("live") is not None:
        yield blocked
        return
    guard_network(monkeypatch, blocked)
    yield blocked
    assert not blocked, (
        f"the network guard blocked attempts while the test ran (counted as a failure even if the error was swallowed): {blocked}"
    )


@pytest.fixture
def unhurried(monkeypatch: pytest.MonkeyPatch) -> None:
    """Raise the library's two wait limits above the fake API's gate limit.

    A test that uses the fetch result then does not fall back to the schedule estimate just because the machine is briefly slow.
    The gate decides when the wait ends.
    """
    monkeypatch.setattr(_adapters, "_FETCH_DEADLINE_SECONDS", 60.0)
    monkeypatch.setattr(_adapters, "_SOCKET_TIMEOUT_SECONDS", 60.0)


@pytest.fixture
def isolated_home(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    """Point the home and cache environment variables at a fresh temporary directory per test and return that directory.

    A generator created without a cache directory uses the operating system's default cache directory. This keeps tests away from
    the user's real cache.
    """
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    return home


@pytest.fixture
def online(monkeypatch: pytest.MonkeyPatch, unhurried: None, isolated_home: pathlib.Path) -> None:
    """Remove the offline variable that the network guard set. Tests that must take the online path request this."""
    monkeypatch.delenv("MACWINUA_OFFLINE")


@pytest.fixture
def fake_api(monkeypatch: pytest.MonkeyPatch, isolated_home: pathlib.Path) -> Iterator[FakeVersionHistoryApi]:
    """Start a fake Version History API on loopback and make the library query it.

    A successful fetch writes the cache file, so the home directory is redirected too and the default cache directory lands under
    the temporary directory.
    At the end it releases blocked handlers, closes the server, and waits for the fetch threads the library ran in the background.
    It then runs garbage collection so any unclosed socket raises a warning. No fetch thread carries over into the next test.
    """
    api = FakeVersionHistoryApi()
    monkeypatch.setattr(_adapters, "API_BASE_URL", api.base_url)
    # The module holds the fetch backoff and the overdue fetches still running. Clear both per test so that one test's failure or
    # stuck fetch does not block the next test's fetch.
    monkeypatch.setattr(_adapters, "_RETRY_AT", {})
    monkeypatch.setattr(_adapters, "_OVERDUE_RUNNING", {})
    try:
        yield api
    finally:
        api.stop()
        unfinished = join_fetch_threads()
        gc.collect()
    assert not api.gate_timed_out, (
        f"the fake API gate was not opened within {GATE_TIMEOUT_SECONDS} seconds and was released by the limit"
    )
    assert not unfinished, f"fetch threads still unfinished after the server was closed: {unfinished}"
