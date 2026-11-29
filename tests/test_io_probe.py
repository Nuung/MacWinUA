"""공개 입구를 새 프로세스에서 써 보아, 공개 이름이 1.0의 최소 표면과 같은지와 네트워크와 파일 쓰기가 없는지 확인한다."""

import json
import os
import pathlib
import subprocess
import sys

import pytest

from tests._support import ROOT


def run_probe(mode: str, offline_env: bool) -> subprocess.CompletedProcess[str]:
    """탐침을 새 프로세스로 돌린다. 오프라인 환경 변수는 `offline_env`가 참일 때만 주고, 아니면 지운다.

    보호막이 모든 시험에 켜 둔 오프라인 환경 변수를 그대로 물려주면, 그 변수 없이 봐야 하는 경로가 변수 덕에 통과한다.
    `-B`로 바이트코드 파일을 쓰지 않게 한다. 감사 훅이 그것을 파일 쓰기로 적기 때문이다.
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


# R-006: 0.5는 안에서 잡혀 사용자에게 올라오지 않는 `APIFetchError`와 `CacheError`를 공개했다.
@pytest.mark.usefixtures("isolated_home")
def test_public_surface_matches_1_0_minimum() -> None:
    """패키지의 공개 이름은 `HeaderGenerator`, `UAError`, `ua` 셋뿐이고 생성기의 공개 메서드는 둘뿐이다.

    다른 시험이 하위 모듈을 import해 패키지에 이름을 더하지 않은 새 프로세스에서 본다.
    """
    result = run_probe("surface", offline_env=True)

    assert result.returncode == 0, f"탐침이 실패로 끝남(종료 코드 {result.returncode}):\n{result.stdout}{result.stderr}"
    # R-006: 0.5는 사용자에게 올라오지 않는 `APIFetchError`와 `CacheError`를 공개하고 잡으라고 안내했다.
    # 1.0이 공개하는 예외는 잘못된 인자를 알리는 `UAError` 하나이고 `ValueError`로도 잡힌다.
    assert json.loads(result.stdout.splitlines()[0]) == {
        "names": ["HeaderGenerator", "UAError", "ua"],
        "all": ["HeaderGenerator", "UAError", "ua"],
        "generator_attributes": ["get_headers", "user_agent"],
        "ua_is_generator": True,
        "error_is_value_error": True,
    }, f"공개 표면이 1.0의 최소 표면과 다름: {result.stdout}"


@pytest.mark.parametrize(
    ("mode", "offline_env"),
    [
        pytest.param("import", False, id="import"),
        pytest.param("offline-arg", False, id="offline-arg"),
        pytest.param("offline-env", True, id="offline-env"),
    ],
)
def test_io_probe_makes_no_network_write_or_stderr(mode: str, offline_env: bool, isolated_home: pathlib.Path) -> None:
    """패키지를 import하기만 할 때와 오프라인으로 헤더를 만들 때는 네트워크 호출도 파일 쓰기도 stderr 출력도 없다.

    오프라인은 생성자 인자로 켠 경우와 환경 변수로 켠 경우를 따로 본다. 캐시를 읽으려고 홈 아래를 여는 일도 없어야 한다.
    """
    result = run_probe(mode, offline_env)

    assert result.returncode == 0, f"탐침이 실패로 끝남(종료 코드 {result.returncode}):\n{result.stdout}{result.stderr}"
    assert result.stderr == "", f"stderr에 출력이 있음:\n{result.stderr}"
    events = json.loads(result.stdout.splitlines()[-1])
    assert events == [], f"네트워크나 파일 사건이 있음: {events}"
    created = sorted(isolated_home.rglob("*"))
    assert not created, f"홈 아래에 파일이나 디렉터리가 생김: {created}"
