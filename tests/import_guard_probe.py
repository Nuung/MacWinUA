"""Probe test that records whether the network guard was active while the module was loaded.

The file name does not match the collection rule, so the default run skips it and the guard test selects it separately.
The state below is measured when this module is loaded, before the per-test fixture is installed.
"""

import os
import socket
from collections.abc import Callable

from tests import _collection_guard
from tests._support import NetworkGuardError


def blocked_by_guard(attempt: Callable[[], object]) -> bool:
    """Return true if the network guard blocks the attempt. Return false if another error occurs because the guard is missing, or
    if the attempt goes through."""
    try:
        attempt()
    except NetworkGuardError:
        return True
    except OSError:
        return False
    return False


def connect_with_closed_socket() -> None:
    """Connect to a non-loopback address with a closed socket. Even without the guard, the operating system rejects it at once and
    no packet goes out."""
    closed = socket.socket()
    closed.close()
    closed.connect(("192.0.2.1", 80))


OFFLINE_AT_IMPORT = os.environ.get("MACWINUA_OFFLINE")
CONNECT_BLOCKED_AT_IMPORT = blocked_by_guard(connect_with_closed_socket)
# The address is numeric, so no DNS query goes out even without the guard.
LOOKUP_BLOCKED_AT_IMPORT = blocked_by_guard(lambda: socket.getaddrinfo("192.0.2.1", 80))
# This triggers the guard on purpose, so clear the list the collection-phase guard recorded. If left, the guard fails the run.
_collection_guard.BLOCKED.clear()


def test_probe_module_was_imported_under_guard() -> None:
    """While this module was loaded, the offline variable was set and non-loopback connects and name lookups were blocked."""
    assert OFFLINE_AT_IMPORT == "1", f"MACWINUA_OFFLINE was not 1 when the module was loaded: {OFFLINE_AT_IMPORT!r}"
    assert CONNECT_BLOCKED_AT_IMPORT, "the network guard did not block a non-loopback connect while the module was loaded"
    assert LOOKUP_BLOCKED_AT_IMPORT, "the network guard did not block a non-loopback name lookup while the module was loaded"
