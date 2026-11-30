"""설치본 스모크 도구가 저장소 안의 패키지나 배포 정보 없는 패키지를 제대로 된 설치본으로 잘못 보지 않는지 확인한다."""

import os
import pathlib
import shutil
import subprocess
import sys

import pytest

from tests._support import ROOT


def test_smoke_fails_when_package_is_loaded_from_repo() -> None:
    """저장소 루트에서 `-I` 없이 돌리면 패키지가 저장소에서 적재되므로, 스모크 도구는 검사하지 않고 종료 코드 3으로 끝난다.

    종료 코드 3은 도구 파일이 없을 때 Python이 내는 2와 구별된다. 까닭은 stderr에 「Loaded from inside the repository」로 알린다.
    설치 방식과 상관없이 저장소의 패키지가 잡히게 저장소 루트를 모듈 검색 경로에 넣는다.
    """
    result = subprocess.run(
        [sys.executable, "-B", "tools/smoke_installed.py"],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 3, f"저장소의 패키지를 적재했는데 종료 코드가 3이 아님({result.returncode}):\n{result.stderr}"
    assert "Loaded from inside the repository" in result.stderr, (
        f"stderr가 저장소 안에서 적재됐다고 알리지 않음:\n{result.stderr}"
    )


# R-063: 도구가 버전을 찍기만 하고 견주지 않아, 배포 정보 없이 적재된 패키지도 0으로 끝났다.
@pytest.mark.usefixtures("isolated_home")
def test_r063_smoke_fails_when_package_has_no_distribution_info(tmp_path: pathlib.Path) -> None:
    """배포 정보 없이 저장소 밖에서 적재된 패키지는 버전이 `0+unknown`이므로, 스모크 도구는 까닭을 알리고 1로 끝난다.

    설치본에는 늘 배포 정보가 있다. 패키지 파일만 저장소 밖 임시 디렉터리에 복사해 모듈 검색 경로에 넣고,
    `-S`로 site-packages를 빼서 개발 환경에 깔린 이 패키지의 배포 정보도 찾지 못하게 한다.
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
        f"복사한 패키지를 적재하지 않음:\n{result.stdout}"
    )
    assert result.returncode == 1, f"배포 정보 없는 적재인데 종료 코드가 1이 아님({result.returncode}):\n{result.stdout}"
    assert "0+unknown" in result.stderr, f"stderr가 배포 정보 없는 버전을 알리지 않음:\n{result.stderr}"
