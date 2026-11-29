"""모든 시험에 걸리는 보호막(오프라인 환경 변수, 프록시 정리, 루프백 밖 연결과 이름 조회 차단)을 확인한다."""

import os
import socket
import subprocess
import sys
from collections.abc import Iterator

import pytest

from tests._support import PROXY_VARIABLES, ROOT, NetworkGuardError


@pytest.fixture(scope="module", autouse=True)
def planted_proxy_env() -> Iterator[None]:
    """이 파일의 시험이 도는 동안 프록시 변수를 심어 둔다. 개발자 환경에 없어도 보호막이 지우는지 볼 수 있다."""
    with pytest.MonkeyPatch.context() as patch:
        for name in PROXY_VARIABLES:
            patch.setenv(name, "http://192.0.2.1:3128")
        yield


def test_network_guard_rejects_non_loopback_connect(offline_guard: list[str]) -> None:
    """루프백이 아닌 주소로 가는 연결은 보호막이 막고, 실제 연결은 시작도 하지 않는다. 막은 시도는 보호막의 목록에 적힌다."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        # 보호막이 없어도 시험이 멈추지 않게 기다리지 않는 소켓으로 둔다.
        sock.settimeout(0)
        # 192.0.2.1은 문서용으로 떼어 둔 주소(TEST-NET-1)라 실제 호스트가 없다.
        with pytest.raises(NetworkGuardError, match=r"192\.0\.2\.1"):
            sock.connect(("192.0.2.1", 80))
        # 운영체제는 연결을 시작할 때 로컬 포트를 잡는다. 0이면 패킷이 나가지 않은 것이다.
        assert sock.getsockname()[1] == 0, f"실제 연결을 시작해 로컬 포트가 잡힘: {sock.getsockname()}"
    assert offline_guard == ["연결 ('192.0.2.1', 80)"], f"막은 연결이 보호막의 목록에 적히지 않음: {offline_guard}"
    # 일부러 건드린 것이라 목록을 비운다. 남겨 두면 보호막이 이 시험을 실패시킨다.
    offline_guard.clear()


def test_network_guard_rejects_non_loopback_getaddrinfo(offline_guard: list[str]) -> None:
    """루프백이 아닌 호스트의 이름 조회는 보호막이 막는다. 이름으로 연결하면 연결보다 먼저 DNS 질의가 나가기 때문이다.

    막은 시도는 보호막의 목록에 적힌다.
    """
    # 숫자 주소는 질의 없이 풀린다. 보호막이 없을 때 이 시험이 질의를 내기 전에 여기서 실패하게 먼저 본다.
    with pytest.raises(NetworkGuardError, match=r"192\.0\.2\.1"):
        socket.getaddrinfo("192.0.2.1", 80)
    # `.invalid`는 실제 호스트가 없게 떼어 둔 최상위 도메인이다.
    with pytest.raises(NetworkGuardError, match=r"example\.invalid"):
        socket.getaddrinfo("example.invalid", 443)
    assert offline_guard == ["이름 조회 '192.0.2.1'", "이름 조회 'example.invalid'"], (
        f"막은 이름 조회가 보호막의 목록에 적히지 않음: {offline_guard}"
    )
    # 일부러 건드린 것이라 목록을 비운다. 남겨 두면 보호막이 이 시험을 실패시킨다.
    offline_guard.clear()


def test_guard_violation_swallowed_in_thread_fails_the_test() -> None:
    """보호막이 막은 시도는 그 오류를 삼켜도 시험을 실패시킨다.

    라이브러리의 조회 스레드는 어떤 오류도 밖으로 내보내지 않는다. 가짜 API 없이 온라인으로 간 시험이
    조용히 일정 추정으로 통과하지 않게, 막은 시도가 있었으면 보호막이 정리 단계에서 그 시험을 실패로 만든다.
    """
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "tests/guard_probe.py"],
        cwd=ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 1, f"오류를 삼킨 탐침 시험이 실패로 끝나지 않음(종료 코드 {result.returncode}):\n{result.stdout}"
    assert "1 passed, 1 error" in result.stdout, f"본문은 통과하고 정리 단계에서 실패한 꼴이 아님:\n{result.stdout}"
    assert "192.0.2.1" in result.stdout, f"실패 메시지가 막은 주소를 알리지 않음:\n{result.stdout}"


def test_guard_is_active_while_test_modules_are_imported() -> None:
    """시험 모듈을 읽는 동안에도 오프라인 환경 변수가 켜져 있고 루프백 밖 연결과 이름 조회가 막힌다.

    시험마다 거는 보호막 고정물이 걸리기 전의 일이다.

    패키지나 시험 모듈이 import될 때 온라인 조회를 하는 코드가 끼어도, 실제 API에 닿거나 사용자 홈에 캐시를 쓰지 않게 한다.
    탐침 시험이 모듈을 읽는 때의 상태를 적어 두고, 그 상태를 새 pytest 프로세스에서 확인한다.
    오프라인 환경 변수는 물려주지 않는다. 물려주면 보호막이 없어도 탐침이 그 변수를 본다.
    """
    environment = {name: value for name, value in os.environ.items() if name != "MACWINUA_OFFLINE"}

    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "tests/import_guard_probe.py"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, f"모듈을 읽는 동안 보호막이 걸려 있지 않음:\n{result.stdout}{result.stderr}"
    assert "1 passed" in result.stdout, f"탐침 시험 하나가 통과한 꼴이 아님:\n{result.stdout}"


def test_guard_violation_swallowed_while_test_modules_are_imported_fails_the_run() -> None:
    """시험 모듈을 읽는 동안 보호막이 막은 시도는 그 오류를 삼켜도 실행을 실패시킨다.

    import될 때 온라인 조회를 하고 오류를 삼키는 코드가 끼면, 조용히 일정 추정으로 넘어가 시험이 통과하는 일이 없게 한다.
    수집이 끝날 때 막은 시도를 알리고, 시험을 돌리지 않은 채 실패로 끝내는지 새 pytest 프로세스에서 본다.
    """
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "tests/swallowing_import_probe.py"],
        cwd=ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=60,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 1, f"수집 중 오류를 삼킨 실행이 실패로 끝나지 않음(종료 코드 {result.returncode}):\n{output}"
    assert "passed" not in result.stdout, f"막은 시도가 있는데 시험을 돌림:\n{output}"
    assert "192.0.2.1" in output, f"실패 메시지가 막은 주소를 알리지 않음:\n{output}"


def test_offline_env_is_set_for_every_test() -> None:
    """시험은 따로 청하지 않아도 오프라인 환경 변수가 켜진 채로 돈다."""
    assert os.environ.get("MACWINUA_OFFLINE") == "1", f"MACWINUA_OFFLINE이 1이 아님: {os.environ.get('MACWINUA_OFFLINE')!r}"


def test_proxy_env_is_cleared_for_every_test() -> None:
    """시험은 프록시를 거치지 않는다. 프록시 변수는 지워지고 `no_proxy`가 모든 호스트를 가리킨다."""
    assert os.environ.get("no_proxy") == "*", f"no_proxy가 *가 아님: {os.environ.get('no_proxy')!r}"
    leftover = [name for name in PROXY_VARIABLES if name in os.environ]
    assert not leftover, f"프록시 변수가 지워지지 않음: {leftover}"


@pytest.mark.live
def test_live_probe_runs_without_guard() -> None:
    """`live` 표식이 붙은 시험은 실제 네트워크를 써야 하므로 보호막도 오프라인 환경 변수도 걸리지 않는다."""
    assert "MACWINUA_OFFLINE" not in os.environ, f"live 시험에 MACWINUA_OFFLINE이 있음: {os.environ['MACWINUA_OFFLINE']!r}"
    # 원래 `connect`는 C로 된 부모 클래스에 있고 `getaddrinfo`는 socket 모듈의 함수다. 보호막은 둘을 시험 도우미의 함수로 바꾼다.
    assert "connect" not in vars(socket.socket), "live 시험의 socket.connect가 보호막으로 바뀌어 있음"
    assert socket.getaddrinfo.__module__ == "socket", "live 시험의 getaddrinfo가 보호막으로 바뀌어 있음"


def test_live_marked_tests_are_not_guarded() -> None:
    """`live` 표식 시험은 기본 실행에서 빠지므로, 표식을 골라 따로 돌려 보호막이 걸리지 않는지 본다."""
    environment = {name: value for name, value in os.environ.items() if name != "MACWINUA_OFFLINE"}
    probe = "tests/test_test_guards.py::test_live_probe_runs_without_guard"

    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-m", "live", "-p", "no:cacheprovider", "-q", probe],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, f"live 표식 시험이 보호막 없이 통과하지 못함:\n{result.stdout}{result.stderr}"
