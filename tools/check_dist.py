"""Check the wheel and sdist in a distribution directory and print their file lists.

The files must match the expected list, and there must be no runtime dependencies.

Usage (from the repository root):
    uv build --no-sources
    uv run python tools/check_dist.py dist
"""

import argparse
import pathlib
import sys
import tarfile
import tomllib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Files that belong to the package. Tests and tools are not shipped in the distributions.
PACKAGE_FILES = (
    "macwinua/__init__.py",
    "macwinua/_adapters.py",
    "macwinua/_chrome.py",
    "macwinua/_generator.py",
    "macwinua/_release_schedule.py",
    "macwinua/py.typed",
)


def expected_wheel_files(version: str) -> set[str]:
    """Return the files the wheel must hold.

    The metadata set (PEP 427) and the license files (PEP 639) come with the package files.
    """
    dist_info = f"macwinua-{version}.dist-info"
    return {*PACKAGE_FILES, *(f"{dist_info}/{name}" for name in ("METADATA", "WHEEL", "RECORD", "licenses/LICENSE.md"))}


def expected_sdist_files(version: str) -> set[str]:
    """Return the files the sdist must hold.

    When uv_build rewrites `pyproject.toml`, it also ships the original as `pyproject.toml.orig`.
    """
    top_files = ("PKG-INFO", "pyproject.toml", "pyproject.toml.orig", "README.md", "LICENSE.md")
    return {f"macwinua-{version}/{name}" for name in (*top_files, *PACKAGE_FILES)}


def requirements(metadata: str) -> list[str]:
    """Return the runtime dependencies (`Requires-Dist`) listed in the metadata text."""
    prefix = "Requires-Dist:"
    return [line.removeprefix(prefix).strip() for line in metadata.splitlines() if line.startswith(prefix)]


def wheel_contents(path: pathlib.Path, metadata_name: str) -> tuple[set[str], str]:
    """Return the wheel's file names (directory entries left out) and its METADATA text.

    The text is empty when METADATA is missing.
    """
    with zipfile.ZipFile(path) as wheel:
        names = {info.filename for info in wheel.infolist() if not info.is_dir()}
        metadata = wheel.read(metadata_name).decode("utf-8") if metadata_name in names else ""
    return names, metadata


def sdist_contents(path: pathlib.Path, metadata_name: str) -> tuple[set[str], str]:
    """Return the sdist's file names (directory entries left out) and its PKG-INFO text.

    Read the listing and that one file without unpacking.
    """
    with tarfile.open(path, "r:gz") as sdist:
        members = {member.name: member for member in sdist.getmembers() if not member.isdir()}
        file = sdist.extractfile(members[metadata_name]) if metadata_name in members else None
        metadata = file.read().decode("utf-8") if file is not None else ""
    return set(members), metadata


def file_violations(kind: str, found: set[str], expected: set[str]) -> list[str]:
    """Return a reason for each difference between the found file list and the expected one."""
    violations = [f"missing from the {kind}: {name}" for name in sorted(expected - found)]
    violations += [f"unexpected in the {kind}: {name}" for name in sorted(found - expected)]
    return violations


def dist_violations(directory: pathlib.Path, version: str) -> tuple[list[str], list[str]]:
    """Check the distribution directory and return (file listing to print, violation reasons).

    The reasons are empty when there is no violation.
    """
    wheel_name = f"macwinua-{version}-py3-none-any.whl"
    sdist_name = f"macwinua-{version}.tar.gz"
    # Files such as the `.gitignore` that uv build leaves alongside are not distributions, so skip them.
    archives = sorted(path.name for path in directory.iterdir() if path.name.endswith((".whl", ".tar.gz")))
    if archives != sorted([wheel_name, sdist_name]):
        return [], [f"the distributions are not exactly {wheel_name} and {sdist_name}: {archives}"]
    wheel_files, wheel_metadata = wheel_contents(directory / wheel_name, f"macwinua-{version}.dist-info/METADATA")
    sdist_files, sdist_metadata = sdist_contents(directory / sdist_name, f"macwinua-{version}/PKG-INFO")
    violations = file_violations("wheel", wheel_files, expected_wheel_files(version))
    violations += file_violations("sdist", sdist_files, expected_sdist_files(version))
    violations += [f"wheel METADATA has a runtime dependency: {name}" for name in requirements(wheel_metadata)]
    violations += [f"sdist PKG-INFO has a runtime dependency: {name}" for name in requirements(sdist_metadata)]
    listing = [f"{wheel_name} ({len(wheel_files)} files)", *sorted(wheel_files)]
    listing += [f"{sdist_name} ({len(sdist_files)} files)", *sorted(sdist_files)]
    return listing, violations


def main() -> int:
    """Check the distribution directory from the command line against the version in `pyproject.toml`.

    On a violation, report the reasons and exit with 1.
    """
    parser = argparse.ArgumentParser(description="Check the file list and runtime dependencies of the distributions.")
    parser.add_argument("directory", type=pathlib.Path, help="directory where uv build put the distributions")
    options = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

    listing, violations = dist_violations(options.directory, version)
    print("\n".join(listing))
    if violations:
        print("Distribution check failed:\n" + "\n".join(violations), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
