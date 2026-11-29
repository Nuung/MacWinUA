"""네트워크와 파일 쓰기를 지켜보는 감사 훅. import되는 순간 훅을 걸어, 본 사건을 적어 두고 그 동작을 막는다.

감사 훅은 한 번 걸면 뗄 수 없으므로 시험 프로세스가 아니라 따로 띄운 프로세스에서만 import한다.
패키지를 읽는 동안의 일도 보려면 `macwinua`보다 먼저 import해야 한다.
홈 디렉터리 아래를 여는 일은 읽기여도 적는다. 기본 캐시 디렉터리가 거기 있기 때문이다.
그래서 띄우는 쪽이 홈을 가리키는 환경 변수를 빈 임시 디렉터리로 돌려 둔다.
"""

import json
import os
import sys

assert "macwinua" not in sys.modules, "감사 훅을 걸기 전에 macwinua가 이미 import되어 있음"

# 네트워크로 나가거나 파일 시스템을 바꾸는 감사 사건이다. `os.replace`는 `os.rename` 사건으로 온다.
# 파일의 권한, 시각, 길이를 바꾸는 일과 링크 만들기, 디렉터리 지우기도 파일 쓰기로 본다.
WATCHED_EVENTS = frozenset(
    {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.sendto",
        "urllib.Request",
        "os.mkdir",
        "os.rename",
        "os.remove",
        "os.rmdir",
        "os.chmod",
        "os.utime",
        "os.truncate",
        "os.symlink",
        "os.link",
        "tempfile.mkstemp",
    }
)
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
WRITE_MODE_LETTERS = frozenset("wax+")
# 끝에 경로 구분자를 붙여 둔다. 이름의 앞머리만 같은 이웃 디렉터리를 홈 아래로 보지 않는다.
HOME_PREFIX = os.path.join(os.path.expanduser("~"), "")
# 훅이 본 사건을 일어난 순서대로 적어 둔 목록이다.
events: list[str] = []


def _is_watched_open(path: object, mode: object, flags: object) -> bool:
    """`open` 사건이 쓰려고 여는 것이거나 홈 디렉터리 아래를 여는 것이면 참이다.

    내장 `open`은 모드 글자를, `os.open`은 플래그를 준다.
    """
    if isinstance(mode, str) and WRITE_MODE_LETTERS.intersection(mode):
        return True
    if isinstance(flags, int) and flags & WRITE_FLAGS:
        return True
    return isinstance(path, str | bytes | os.PathLike) and os.path.abspath(os.fsdecode(path)).startswith(HOME_PREFIX)


def _audit(event: str, arguments: tuple[object, ...]) -> None:
    """지켜보는 사건이면 적고 오류를 내어 그 동작을 막는다. 탐침이 틀린 코드를 돌려도 요청이나 파일이 밖으로 나가지 않는다."""
    if event == "open":
        if not _is_watched_open(*arguments):
            return
    elif event not in WATCHED_EVENTS:
        return
    description = f"{event} {arguments!r}"
    events.append(description)
    raise RuntimeError(f"감사 훅이 막음: {description}")


def report() -> None:
    """지금까지 본 사건 목록을 JSON 한 줄로 표준 출력에 찍는다. 아무 일도 없었으면 빈 목록이다."""
    print(json.dumps(events))


sys.addaudithook(_audit)
