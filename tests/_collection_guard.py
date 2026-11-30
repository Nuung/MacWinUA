"""Network guard installed while test modules are loaded. The pytest `-p` option loads it first, before conftest and the test
modules are imported.

The per-test guard fixture is active only while a test runs. Before that, while conftest, the test modules, and the package are
imported,
this guard also sets the offline variable and blocks non-loopback connects and name lookups. It is undone when collection ends,
and the per-test fixture takes over.
"""

import pytest

from tests._support import guard_network

# Remembers what it changed during collection and undoes it when collection ends.
_PATCH = pytest.MonkeyPatch()
# Attempts the network guard blocked during collection. Even if the error was swallowed, this list exposes it when collection
# ends.
# A probe that triggers the guard on purpose checks the list and then clears it.
BLOCKED: list[str] = []


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests() -> None:
    """Install the network guard before the first conftest is loaded."""
    guard_network(_PATCH, BLOCKED)


def pytest_collection_finish() -> None:
    """Remove the network guard when collection ends. If attempts were blocked meanwhile, fail the run without running any
    test."""
    _PATCH.undo()
    if BLOCKED:
        pytest.exit(
            f"the network guard blocked attempts while test modules were loaded (counted as failure): {BLOCKED}",
            returncode=pytest.ExitCode.TESTS_FAILED,
        )
