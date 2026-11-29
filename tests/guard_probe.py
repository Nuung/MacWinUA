"""보호막 위반을 삼키는 탐침 시험. 파일 이름이 수집 규칙에 맞지 않아 기본 실행에는 들지 않고, 보호막 시험이 따로 골라 돌린다."""

import contextlib
import socket
import threading


def test_probe_swallows_guard_violation_in_thread() -> None:
    """다른 스레드에서 루프백 밖 주소의 이름을 조회하고 오류를 삼킨다. 본문은 통과하고, 실패는 보호막의 정리 단계가 낸다.

    라이브러리의 조회 스레드가 하는 일을 흉내 낸 것이다. 숫자 주소라서 보호막이 없어도 DNS 질의는 나가지 않는다.
    """

    def lookup_and_swallow() -> None:
        with contextlib.suppress(Exception):
            socket.getaddrinfo("192.0.2.1", 80)

    thread = threading.Thread(target=lookup_and_swallow)
    thread.start()
    thread.join()
