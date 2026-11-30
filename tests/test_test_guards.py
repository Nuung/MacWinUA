"""Check the network guard applied to every test (offline variable, proxy cleanup, blocking non-loopback connects and name
lookups)."""

import os
import socket
import subprocess
import sys
from collections.abc import Iterator

import pytest

from tests._support import PROXY_VARIABLES, ROOT, NetworkGuardError


@pytest.fixture(scope="module", autouse=True)
def planted_proxy_env() -> Iterator[None]:
    """Plant proxy variables while this file's tests run. This lets us see the guard remove them even if the developer environment
    has none."""
    with pytest.MonkeyPatch.context() as patch:
        for name in PROXY_VARIABLES:
            patch.setenv(name, "http://192.0.2.1:3128")
        yield


def test_network_guard_rejects_non_loopback_connect(offline_guard: list[str]) -> None:
    """The network guard blocks a connect to a non-loopback address, and the real connection never starts. The blocked attempt is
    recorded in the guard's list."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        # Use a non-blocking socket so the test does not hang even without the guard.
        sock.settimeout(0)
        # 192.0.2.1 is reserved for documentation (TEST-NET-1), so no real host is there.
        with pytest.raises(NetworkGuardError, match=r"192\.0\.2\.1"):
            sock.connect(("192.0.2.1", 80))
        # The operating system picks a local port when a connection starts. If it is 0, no packet went out.
        assert sock.getsockname()[1] == 0, f"a real connection started and a local port was picked: {sock.getsockname()}"
    assert offline_guard == ["connect ('192.0.2.1', 80)"], (
        f"the blocked connect was not recorded in the guard's list: {offline_guard}"
    )
    # This triggers the guard on purpose, so clear the list. If left, the guard fails this test.
    offline_guard.clear()


def test_network_guard_rejects_non_loopback_getaddrinfo(offline_guard: list[str]) -> None:
    """The network guard blocks a name lookup for a non-loopback host, because connecting by name sends a DNS query before the
    connect.

    The blocked attempts are recorded in the guard's list.
    """
    # A numeric address resolves without a query. Check it first so that, without the guard, this test fails here before it sends
    # a query.
    with pytest.raises(NetworkGuardError, match=r"192\.0\.2\.1"):
        socket.getaddrinfo("192.0.2.1", 80)
    # `.invalid` is a top-level domain reserved so that no real host exists under it.
    with pytest.raises(NetworkGuardError, match=r"example\.invalid"):
        socket.getaddrinfo("example.invalid", 443)
    assert offline_guard == ["name lookup '192.0.2.1'", "name lookup 'example.invalid'"], (
        f"the blocked name lookups were not recorded in the guard's list: {offline_guard}"
    )
    # This triggers the guard on purpose, so clear the list. If left, the guard fails this test.
    offline_guard.clear()


def test_guard_violation_swallowed_in_thread_fails_the_test() -> None:
    """An attempt the network guard blocked fails the test even if the error was swallowed.

    The library's fetch thread lets no error out. So that a test that went online without the fake API
    does not pass quietly on the schedule estimate, the guard fails that test in its teardown step if an attempt was blocked.
    """
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "tests/guard_probe.py"],
        cwd=ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 1, (
        f"the probe test that swallowed the error did not end in failure (exit code {result.returncode}):\n{result.stdout}"
    )
    assert "1 passed, 1 error" in result.stdout, (
        f"not the expected shape of a body that passes and a teardown step that fails:\n{result.stdout}"
    )
    assert "192.0.2.1" in result.stdout, f"the failure message does not name the blocked address:\n{result.stdout}"


def test_guard_is_active_while_test_modules_are_imported() -> None:
    """While test modules are loaded, the offline variable is set and non-loopback connects and name lookups are blocked.

    This is before the per-test guard fixture is installed.

    Even if code that does an online fetch slips in when the package or a test module is imported, it must not reach the real API
    or write a cache to the user's home.
    The probe test records the state at module load time, and that state is checked in a new pytest process.
    The offline variable is not inherited. If it were, the probe would see it even without the guard.
    """
    environment = {name: value for name, value in os.environ.items() if name != "MACWINUA_OFFLINE"}

    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "tests/import_guard_probe.py"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, (
        f"the network guard was not active while the module was loaded:\n{result.stdout}{result.stderr}"
    )
    assert "1 passed" in result.stdout, f"not the expected shape of one passing probe test:\n{result.stdout}"


def test_guard_violation_swallowed_while_test_modules_are_imported_fails_the_run() -> None:
    """An attempt the network guard blocked while test modules were loaded fails the run even if the error was swallowed.

    If code that does an online fetch on import and swallows the error slips in, tests must not pass quietly on the schedule
    estimate.
    A new pytest process checks that the blocked attempt is reported when collection ends and the run fails without running any
    test.
    """
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "tests/swallowing_import_probe.py"],
        cwd=ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=60,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 1, (
        f"the run that swallowed an error during collection did not end in failure (exit code {result.returncode}):\n{output}"
    )
    assert "passed" not in result.stdout, f"tests ran even though an attempt was blocked:\n{output}"
    assert "192.0.2.1" in output, f"the failure message does not name the blocked address:\n{output}"


def test_offline_env_is_set_for_every_test() -> None:
    """Tests run with the offline variable set even without requesting it."""
    assert os.environ.get("MACWINUA_OFFLINE") == "1", f"MACWINUA_OFFLINE is not 1: {os.environ.get('MACWINUA_OFFLINE')!r}"


def test_proxy_env_is_cleared_for_every_test() -> None:
    """Tests do not go through a proxy. Proxy variables are removed and `no_proxy` matches all hosts."""
    assert os.environ.get("no_proxy") == "*", f"no_proxy is not *: {os.environ.get('no_proxy')!r}"
    leftover = [name for name in PROXY_VARIABLES if name in os.environ]
    assert not leftover, f"proxy variables were not removed: {leftover}"


@pytest.mark.live
def test_live_probe_runs_without_guard() -> None:
    """A test marked `live` needs the real network, so neither the network guard nor the offline variable is applied."""
    assert "MACWINUA_OFFLINE" not in os.environ, f"MACWINUA_OFFLINE is set in the live test: {os.environ['MACWINUA_OFFLINE']!r}"
    # The original `connect` lives on a parent class written in C, and `getaddrinfo` is a function of the socket module. The guard
    # replaces both with functions from the test helper.
    assert "connect" not in vars(socket.socket), "socket.connect in the live test was replaced by the guard"
    assert socket.getaddrinfo.__module__ == "socket", "getaddrinfo in the live test was replaced by the guard"


def test_live_marked_tests_are_not_guarded() -> None:
    """Tests marked `live` are left out of the default run, so select the marker and run them separately to check that the guard
    is not applied."""
    environment = {name: value for name, value in os.environ.items() if name != "MACWINUA_OFFLINE"}
    probe = "tests/test_test_guards.py::test_live_probe_runs_without_guard"

    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-m", "live", "-p", "no:cacheprovider", "-q", probe],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, f"the live-marked test did not pass without the guard:\n{result.stdout}{result.stderr}"
