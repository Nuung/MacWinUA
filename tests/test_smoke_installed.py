"""설치본 스모크 도구가 저장소 안의 패키지를 설치본으로 잘못 보지 않는지 확인한다."""

import os
import subprocess
import sys

from tests._support import ROOT


def test_smoke_fails_when_package_is_loaded_from_repo() -> None:
    """저장소 루트에서 `-I` 없이 돌리면 패키지가 저장소에서 적재되므로, 스모크 도구는 검사하지 않고 종료 코드 3으로 끝난다.

    종료 코드 3은 도구 파일이 없을 때 Python이 내는 2와 구별된다. 까닭은 stderr에 「저장소 안에서 적재됨」으로 알린다.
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
    assert "저장소 안에서 적재됨" in result.stderr, f"stderr가 저장소 안에서 적재됐다고 알리지 않음:\n{result.stderr}"
