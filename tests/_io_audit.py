"""Audit hook that watches network and file writes. It installs the hook on import, records the events it sees, and blocks the
action.

An audit hook cannot be removed once installed, so import this module only in a separately launched process, never in the test
process.
To also see what happens while the package loads, import it before `macwinua`.
Opening a path under the home directory is recorded even when it is a read, because the default cache directory is there.
So the launching side points the home environment variables at an empty temporary directory.
"""

import json
import os
import sys

assert "macwinua" not in sys.modules, "macwinua was already imported before the audit hook was installed"

# Audit events that reach the network or change the file system. `os.replace` arrives as an `os.rename` event.
# Changing a file's permissions, times, or length, creating links, and removing directories also count as file writes.
WATCHED_EVENTS = frozenset(
    {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.sendto",
        "urllib.Request",
        "os.mkdir",
        "os.rename",
        "os.remove",
        "os.rmdir",
        "os.chmod",
        "os.utime",
        "os.truncate",
        "os.symlink",
        "os.link",
        "tempfile.mkstemp",
    }
)
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
WRITE_MODE_LETTERS = frozenset("wax+")
# A trailing path separator is appended so a neighboring directory that only shares a name prefix is not treated as under the home
# directory.
HOME_PREFIX = os.path.join(os.path.expanduser("~"), "")
# The events the hook saw, in the order they happened.
events: list[str] = []


def _is_watched_open(path: object, mode: object, flags: object) -> bool:
    """Return true if the `open` event opens for writing or opens a path under the home directory.

    The built-in `open` passes mode letters and `os.open` passes flags.
    """
    if isinstance(mode, str) and WRITE_MODE_LETTERS.intersection(mode):
        return True
    if isinstance(flags, int) and flags & WRITE_FLAGS:
        return True
    return isinstance(path, str | bytes | os.PathLike) and os.path.abspath(os.fsdecode(path)).startswith(HOME_PREFIX)


def _audit(event: str, arguments: tuple[object, ...]) -> None:
    """Record a watched event and raise an error to block the action. Even if the probe runs wrong code, no request or file change
    gets out."""
    if event == "open":
        if not _is_watched_open(*arguments):
            return
    elif event not in WATCHED_EVENTS:
        return
    description = f"{event} {arguments!r}"
    events.append(description)
    raise RuntimeError(f"blocked by the audit hook: {description}")


def report() -> None:
    """Print the events seen so far to standard output as one JSON line. The list is empty if nothing happened."""
    print(json.dumps(events))


sys.addaudithook(_audit)
