"""Check that the smoke tool rejects a repository package and a package without distribution info as installs."""

import os
import pathlib
import shutil
import subprocess
import sys

import pytest

from tests._support import ROOT


def test_smoke_fails_when_package_is_loaded_from_repo() -> None:
    """Run from the repository root without `-I`, the package loads from the repository, so the smoke tool exits with 3.

    The tool checks nothing in that case. Exit code 3 differs from the 2 that Python returns when the tool file is missing.
    The reason goes to stderr as "Loaded from inside the repository".
    The repository root is put on the module search path so the repository package is found however the package was installed.
    """
    result = subprocess.run(
        [sys.executable, "-B", "tools/smoke_installed.py"],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 3, (
        f"loaded the repository package but the exit code is not 3 ({result.returncode}):\n{result.stderr}"
    )
    assert "Loaded from inside the repository" in result.stderr, (
        f"stderr does not say the package was loaded from inside the repository:\n{result.stderr}"
    )


# R-063: the tool only printed the version and did not compare it, so a package without distribution info also exited with 0.
@pytest.mark.usefixtures("isolated_home")
def test_r063_smoke_fails_when_package_has_no_distribution_info(tmp_path: pathlib.Path) -> None:
    """A package loaded without distribution info has version `0+unknown`, so the smoke tool reports the reason and exits with 1.

    An installed package always has distribution info. Copy only the package files to a temporary directory outside the repository
    and put it on the module search path.
    `-S` drops site-packages so the distribution info of this package in the development environment cannot be found either.
    """
    shutil.copytree(ROOT / "macwinua", tmp_path / "macwinua", ignore=shutil.ignore_patterns("__pycache__"))

    result = subprocess.run(
        [sys.executable, "-B", "-S", "tools/smoke_installed.py"],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert f"Loaded from: {(tmp_path / 'macwinua').resolve()}" in result.stdout, (
        f"did not load the copied package:\n{result.stdout}"
    )
    assert result.returncode == 1, (
        f"loaded without distribution info but the exit code is not 1 ({result.returncode}):\n{result.stdout}"
    )
    assert "0+unknown" in result.stderr, f"stderr does not report the version without distribution info:\n{result.stderr}"
