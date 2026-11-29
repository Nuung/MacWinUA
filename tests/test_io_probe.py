"""공개 입구를 새 프로세스에서 써 보아, 공개 이름이 1.0의 최소 표면과 같은지와 네트워크와 파일 쓰기가 없는지 확인한다.

그 확인에 쓰는 감사 훅이 지켜보는 파일 사건을 적고 막는지도 본다.
"""

import json
import os
import pathlib
import subprocess
import sys

import pytest

from tests._support import ROOT

# 감사 훅 아래에서 돌릴 프로그램이다. 첫 인자로 받은 디렉터리의 파일과 디렉터리를 바꾸려 한다. 훅이 막으며 낸 오류는 넘긴다.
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


def snapshot(directory: pathlib.Path) -> dict[str, tuple[int, int, int, int]]:
    """디렉터리 아래 항목마다 링크를 따라가지 않고 읽은 모드, 크기, 수정 시각, 링크 수를 돌려준다."""
    entries: dict[str, tuple[int, int, int, int]] = {}
    for path in directory.rglob("*"):
        status = path.lstat()
        entries[path.relative_to(directory).as_posix()] = (status.st_mode, status.st_size, status.st_mtime_ns, status.st_nlink)
    return entries


# R-064: 감사 훅이 파일의 권한, 시각, 길이를 바꾸는 일과 링크 만들기, 디렉터리 지우기를 보지 않아,
# 네트워크와 파일 쓰기가 없어야 하는 시험이 그런 회귀를 놓쳤다.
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
    """감사 훅은 파일 속성과 링크를 바꾸거나 디렉터리를 지우는 사건을 하나씩 적고, 그 동작을 막아 디렉터리를 그대로 둔다."""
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

    assert result.returncode == 0, f"프로그램이 실패로 끝남(종료 코드 {result.returncode}):\n{result.stdout}{result.stderr}"
    events = json.loads(result.stdout.splitlines()[-1])
    assert len(events) == 1 and events[0].startswith(f"{event} "), f"감사 훅이 {event} 사건 하나만 적지 않음: {events}"
    assert snapshot(tmp_path) == before, f"감사 훅이 {event}를 막지 않아 디렉터리가 바뀜"
