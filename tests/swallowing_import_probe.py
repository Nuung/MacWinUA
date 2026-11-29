"""모듈을 읽는 동안 보호막 위반을 삼키는 탐침 시험.

파일 이름이 수집 규칙에 맞지 않아 기본 실행에는 들지 않고, 보호막 시험이 따로 골라 돌린다.
패키지나 시험 모듈이 import될 때 온라인 조회를 하고 그 오류를 삼키는 코드를 흉내 낸다.
숫자 주소라서 보호막이 없어도 DNS 질의는 나가지 않는다.
"""

import contextlib
import socket

with contextlib.suppress(Exception):
    socket.getaddrinfo("192.0.2.1", 80)


def test_probe_module_swallowed_guard_violation_at_import() -> None:
    """본문은 늘 통과한다. 실패는 수집이 끝날 때 보호막이 낸다."""
