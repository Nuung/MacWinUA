"""Probe test that swallows a network guard violation. The file name does not match the collection rule, so the default run skips
it and the guard test selects it separately."""

import contextlib
import socket
import threading


def test_probe_swallows_guard_violation_in_thread() -> None:
    """Look up a non-loopback address in another thread and swallow the error. The body passes, and the guard's teardown step
    raises the failure.

    This imitates what the library's fetch thread does. The address is numeric, so no DNS query goes out even without the guard.
    """

    def lookup_and_swallow() -> None:
        with contextlib.suppress(Exception):
            socket.getaddrinfo("192.0.2.1", 80)

    thread = threading.Thread(target=lookup_and_swallow)
    thread.start()
    thread.join()
