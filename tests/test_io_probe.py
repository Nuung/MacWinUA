"""Use the public entry points in a new process to check that the public names match the minimal 1.0 surface and that there is no
network or file write.

It also checks that the audit hook used for that check records and blocks the file events it watches.
"""

import json
import os
import pathlib
import subprocess
import sys

import pytest

from tests._support import ROOT

# Program to run under the audit hook. It tries to change the files and directories of the directory given as the first argument.
# The error the hook raises when blocking is ignored.
AUDITED_CHANGE = """\
import contextlib
import os
import pathlib
import sys

import tests._io_audit as io_audit

target = pathlib.Path(sys.argv[1])
with contextlib.suppress(RuntimeError):
    {operation}
io_audit.report()
"""


def run_probe(mode: str, offline_env: bool) -> subprocess.CompletedProcess[str]:
    """Run the probe in a new process. The offline variable is passed only when `offline_env` is true, and removed otherwise.

    If the offline variable that the network guard sets for every test were inherited as is, a path that must be checked without
    it would pass thanks to it.
    `-B` stops the process from writing bytecode files, because the audit hook would record that as a file write.
    """
    environment = {name: value for name, value in os.environ.items() if name != "MACWINUA_OFFLINE"}
    if offline_env:
        environment["MACWINUA_OFFLINE"] = "1"
    return subprocess.run(
        [sys.executable, "-B", "-m", "tests.io_probe", mode],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )


# R-006: 0.5 exposed `APIFetchError` and `CacheError`, which are caught internally and never reach the user.
@pytest.mark.usefixtures("isolated_home")
def test_public_surface_matches_1_0_minimum() -> None:
    """The package exposes only `HeaderGenerator`, `UAError`, and `ua`, and the generator exposes only two public methods.

    This is checked in a new process, where no other test has imported a submodule and added a name to the package.
    """
    result = run_probe("surface", offline_env=True)

    assert result.returncode == 0, f"the probe failed (exit code {result.returncode}):\n{result.stdout}{result.stderr}"
    # R-006: 0.5 exposed `APIFetchError` and `CacheError`, which never reach the user, and told users to catch them.
    # The only exception 1.0 exposes is `UAError`, which reports an invalid argument and can also be caught as `ValueError`.
    assert json.loads(result.stdout.splitlines()[0]) == {
        "names": ["HeaderGenerator", "UAError", "ua"],
        "all": ["HeaderGenerator", "UAError", "ua"],
        "generator_attributes": ["get_headers", "user_agent"],
        "ua_is_generator": True,
        "error_is_value_error": True,
    }, f"the public surface differs from the minimal 1.0 surface: {result.stdout}"


@pytest.mark.parametrize(
    ("mode", "offline_env"),
    [
        pytest.param("import", False, id="import"),
        pytest.param("offline-arg", False, id="offline-arg"),
        pytest.param("offline-env", True, id="offline-env"),
    ],
)
def test_io_probe_makes_no_network_write_or_stderr(mode: str, offline_env: bool, isolated_home: pathlib.Path) -> None:
    """Importing the package and building headers offline make no network call, no file write, and no stderr output.

    Offline mode is checked separately when enabled by the constructor argument and by the environment variable. Nothing may open
    a path under the home directory to read the cache either.
    """
    result = run_probe(mode, offline_env)

    assert result.returncode == 0, f"the probe failed (exit code {result.returncode}):\n{result.stdout}{result.stderr}"
    assert result.stderr == "", f"stderr has output:\n{result.stderr}"
    events = json.loads(result.stdout.splitlines()[-1])
    assert events == [], f"there are network or file events: {events}"
    created = sorted(isolated_home.rglob("*"))
    assert not created, f"files or directories were created under the home directory: {created}"


def snapshot(directory: pathlib.Path) -> dict[str, tuple[int, int, int, int]]:
    """Return the mode, size, modification time, and link count of each entry under the directory, read without following
    links."""
    entries: dict[str, tuple[int, int, int, int]] = {}
    for path in directory.rglob("*"):
        status = path.lstat()
        entries[path.relative_to(directory).as_posix()] = (status.st_mode, status.st_size, status.st_mtime_ns, status.st_nlink)
    return entries


# R-064: the audit hook did not watch changes to a file's permissions, times, or length, creating links, or removing directories,
# so the test that requires no network or file write missed such regressions.
@pytest.mark.usefixtures("isolated_home")
@pytest.mark.parametrize(
    ("event", "operation"),
    [
        pytest.param("os.chmod", 'os.chmod(target / "file", 0o600)', id="os.chmod"),
        pytest.param("os.utime", 'os.utime(target / "file", (0, 0))', id="os.utime"),
        pytest.param("os.truncate", 'os.truncate(target / "file", 0)', id="os.truncate"),
        pytest.param("os.symlink", 'os.symlink(target / "file", target / "symlink")', id="os.symlink"),
        pytest.param("os.link", 'os.link(target / "file", target / "hardlink")', id="os.link"),
        pytest.param("os.rmdir", 'os.rmdir(target / "dir")', id="os.rmdir"),
    ],
)
def test_r064_io_audit_records_and_blocks_file_change(event: str, operation: str, tmp_path: pathlib.Path) -> None:
    """The audit hook records each event that changes file attributes or links or removes a directory, and blocks the action so
    the directory stays as it was."""
    (tmp_path / "file").write_text("x", encoding="utf-8")
    (tmp_path / "file").chmod(0o644)
    (tmp_path / "dir").mkdir()
    before = snapshot(tmp_path)

    result = subprocess.run(
        [sys.executable, "-B", "-", str(tmp_path)],
        input=AUDITED_CHANGE.format(operation=operation),
        cwd=ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, f"the program failed (exit code {result.returncode}):\n{result.stdout}{result.stderr}"
    events = json.loads(result.stdout.splitlines()[-1])
    assert len(events) == 1 and events[0].startswith(f"{event} "), (
        f"the audit hook did not record exactly one {event} event: {events}"
    )
    assert snapshot(tmp_path) == before, f"the audit hook did not block {event}, so the directory changed"
