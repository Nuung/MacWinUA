"""Check that the distribution check tool verifies the file lists and runtime dependencies of the wheel and sdist."""

import dataclasses
import io
import pathlib
import sys
import tarfile
import zipfile
from collections.abc import Callable

import pytest

from tests._support import ROOT, load_pyproject, pyproject_value
from tools import check_dist

VERSION = pyproject_value(load_pyproject(), "project", "version")
DIST_INFO = f"macwinua-{VERSION}.dist-info"
SDIST_TOP = f"macwinua-{VERSION}"
# Files that belong to the package. Tests and tools are not shipped in the distributions.
PACKAGE_FILES = (
    "macwinua/__init__.py",
    "macwinua/_adapters.py",
    "macwinua/_chrome.py",
    "macwinua/_generator.py",
    "macwinua/_release_schedule.py",
    "macwinua/py.typed",
)
METADATA = f"Metadata-Version: 2.4\nName: macwinua\nVersion: {VERSION}\nRequires-Python: >=3.11\n"


@dataclasses.dataclass
class Dist:
    """A distribution built by a test.

    Extra archive names can be added, and the wheel and sdist map the file names inside to their contents.
    """

    wheel: dict[str, str]
    sdist: dict[str, str]
    other_archives: list[str] = dataclasses.field(default_factory=list)


def expected_dist() -> Dist:
    """Return a distribution with exactly the expected 10 wheel files and 11 sdist files (PEP 427, PEP 639, uv_build docs)."""
    wheel = {name: "" for name in PACKAGE_FILES}
    wheel.update(
        {
            f"{DIST_INFO}/METADATA": METADATA,
            f"{DIST_INFO}/WHEEL": "Wheel-Version: 1.0\n",
            f"{DIST_INFO}/RECORD": "",
            f"{DIST_INFO}/licenses/LICENSE.md": "MIT\n",
        }
    )
    sdist = {f"{SDIST_TOP}/{name}": "" for name in PACKAGE_FILES}
    sdist.update(
        {
            f"{SDIST_TOP}/PKG-INFO": METADATA,
            f"{SDIST_TOP}/pyproject.toml": "",
            # uv_build puts the rewritten pyproject.toml in the sdist and ships the pre-rewrite original under this name.
            # This does not depend on --no-sources.
            f"{SDIST_TOP}/pyproject.toml.orig": "",
            f"{SDIST_TOP}/README.md": "",
            f"{SDIST_TOP}/LICENSE.md": "MIT\n",
        }
    )
    return Dist(wheel, sdist)


def directory_entry(name: str) -> tarfile.TarInfo:
    """Build a directory entry for a tar file."""
    entry = tarfile.TarInfo(name)
    entry.type = tarfile.DIRTYPE
    return entry


def write_dist(directory: pathlib.Path, dist: Dist) -> None:
    """Write the distribution to a directory.

    Like a real build, put directory entries in the archives and a `.gitignore` in the directory.
    """
    directory.mkdir()
    (directory / ".gitignore").write_text("*", encoding="utf-8")
    with zipfile.ZipFile(directory / f"macwinua-{VERSION}-py3-none-any.whl", "w") as wheel:
        for folder in ("macwinua/", f"{DIST_INFO}/", f"{DIST_INFO}/licenses/"):
            wheel.writestr(folder, "")
        for name, text in dist.wheel.items():
            wheel.writestr(name, text)
    with tarfile.open(directory / f"macwinua-{VERSION}.tar.gz", "w:gz") as sdist:
        for folder in (SDIST_TOP, f"{SDIST_TOP}/macwinua"):
            sdist.addfile(directory_entry(folder))
        for name, text in dist.sdist.items():
            data = text.encode("utf-8")
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            sdist.addfile(entry, io.BytesIO(data))
    for name in dist.other_archives:
        (directory / name).write_bytes(b"")


def add_wheel_module(dist: Dist) -> str:
    """Add a 0.5 module that is not in the expected list to the wheel."""
    dist.wheel["macwinua/core.py"] = ""
    return "macwinua/core.py"


def drop_wheel_marker(dist: Dist) -> str:
    """Remove the type marker file from the wheel."""
    del dist.wheel["macwinua/py.typed"]
    return "macwinua/py.typed"


def add_sdist_tests(dist: Dist) -> str:
    """Add a test file to the sdist."""
    dist.sdist[f"{SDIST_TOP}/tests/conftest.py"] = ""
    return f"{SDIST_TOP}/tests/conftest.py"


def drop_sdist_readme(dist: Dist) -> str:
    """Remove the README from the sdist."""
    del dist.sdist[f"{SDIST_TOP}/README.md"]
    return f"{SDIST_TOP}/README.md"


def require_in_wheel(dist: Dist) -> str:
    """Add a runtime dependency to the wheel METADATA."""
    dist.wheel[f"{DIST_INFO}/METADATA"] += "Requires-Dist: requests>=2\n"
    return "requests>=2"


def require_in_sdist(dist: Dist) -> str:
    """Add a runtime dependency to the sdist PKG-INFO."""
    dist.sdist[f"{SDIST_TOP}/PKG-INFO"] += "Requires-Dist: requests>=2\n"
    return "requests>=2"


def leave_old_wheel(dist: Dist) -> str:
    """Leave a wheel of another version, built earlier, in the distribution directory."""
    dist.other_archives.append("macwinua-0.5.250826-py3-none-any.whl")
    return "macwinua-0.5.250826-py3-none-any.whl"


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(add_wheel_module, id="wheel-extra-file"),
        pytest.param(drop_wheel_marker, id="wheel-missing-file"),
        pytest.param(add_sdist_tests, id="sdist-extra-file"),
        pytest.param(drop_sdist_readme, id="sdist-missing-file"),
        pytest.param(require_in_wheel, id="wheel-requires-dist"),
        pytest.param(require_in_sdist, id="sdist-requires-dist"),
        pytest.param(leave_old_wheel, id="extra-archive"),
    ],
)
def test_check_dist_fails_on_extra_or_missing_files_or_requires_dist(
    change: Callable[[Dist], str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Changing one thing in the expected list makes the check fail.

    The change is an extra file, a missing file, a runtime dependency, or another distribution mixed in.

    The reason goes to stderr. The positive test below covers accepting the distribution before the change.
    """
    changed = expected_dist()
    culprit = change(changed)
    write_dist(tmp_path / "dist", changed)
    monkeypatch.setattr(sys, "argv", ["check_dist.py", str(tmp_path / "dist")])

    exit_code = check_dist.main()

    error = capsys.readouterr().err
    assert exit_code == 1, f"changed distribution but the exit code is not 1: {exit_code}"
    assert culprit in error, f"did not report the reason ({culprit}) on stderr: {error!r}"


def test_check_dist_accepts_expected_dist_and_lists_its_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The check tool accepts a wheel and sdist that match the expected list, and prints every file in each archive."""
    write_dist(tmp_path / "dist", expected_dist())
    monkeypatch.setattr(sys, "argv", ["check_dist.py", str(tmp_path / "dist")])

    exit_code = check_dist.main()

    listing = capsys.readouterr().out
    assert exit_code == 0, f"did not accept a distribution that matches the expected list (exit code {exit_code})"
    unlisted = [name for name in [*expected_dist().wheel, *expected_dist().sdist] if name not in listing]
    assert not unlisted, f"did not print the whole file list of the distribution: {unlisted}\n{listing}"


def test_check_dist_package_files_match_package_directory() -> None:
    """The package files the distribution check tool expects are the files that exist in the repository `macwinua/`.

    Bytecode caches are left out.
    """
    actual = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "macwinua").rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }

    assert set(check_dist.PACKAGE_FILES) == actual, (
        f"the package file list of the check tool differs from the real files. "
        f"Only in the list: {sorted(set(check_dist.PACKAGE_FILES) - actual)}, "
        f"only in the directory: {sorted(actual - set(check_dist.PACKAGE_FILES))}"
    )
