"""Probe test that swallows a network guard violation while the module is loaded.

The file name does not match the collection rule, so the default run skips it and the guard test selects it separately.
It imitates code that does an online fetch when the package or a test module is imported and swallows the error.
The address is numeric, so no DNS query goes out even without the guard.
"""

import contextlib
import socket

with contextlib.suppress(Exception):
    socket.getaddrinfo("192.0.2.1", 80)


def test_probe_module_swallowed_guard_violation_at_import() -> None:
    """The body always passes. The network guard raises the failure when collection ends."""
