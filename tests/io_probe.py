"""공개 입구를 새 프로세스에서 써 보고, 그동안 감사 훅이 본 네트워크와 파일 사건을 알리는 탐침.

저장소 루트에서 `python -B -m tests.io_probe <모드>`로 돌린다. 파일 이름이 수집 규칙에 맞지 않아 시험으로 수집되지 않는다.
감사 훅은 `macwinua`보다 먼저 걸어야 하므로 아래 import의 순서에 뜻이 있다.
"""

import contextlib
import json
import sys
from typing import Literal

import tests._io_audit as io_audit

# isort: split
import macwinua

PLATFORMS: tuple[Literal["mac", "win"], ...] = ("mac", "win")


def exercise(generator: macwinua.HeaderGenerator) -> None:
    """두 플랫폼과 받는 메이저 셋으로 User-Agent와 헤더를 여러 번 만든다.

    버전은 첫 호출에서 구한 메이저로 센다. 그 뒤에 오늘의 메이저가 바뀌어 범위를 벗어난 버전의 `UAError`는 넘긴다.
    """
    current = int(generator.user_agent("mac").partition("Chrome/")[2].partition(".")[0])
    for _ in range(3):
        generator.user_agent()
        generator.get_headers()
        for platform in PLATFORMS:
            generator.user_agent(platform)
            generator.get_headers(platform, None, {"X-Probe": "1"})
            for version in (current, current - 1, current - 2):
                with contextlib.suppress(macwinua.UAError):
                    generator.user_agent(platform, version)
                    generator.get_headers(platform, version, {"X-Probe": "1"})


def surface() -> dict[str, object]:
    """패키지가 밖에 내놓은 이름을 모아 돌려준다."""
    return {
        "names": sorted(name for name in dir(macwinua) if not name.startswith("_")),
        "all": sorted(macwinua.__all__),
        "generator_attributes": sorted(name for name in dir(macwinua.HeaderGenerator) if not name.startswith("_")),
        "ua_is_generator": isinstance(macwinua.ua, macwinua.HeaderGenerator),
        "error_is_value_error": issubclass(macwinua.UAError, ValueError),
    }


def main() -> int:
    """인자로 받은 모드를 돌리고, 마지막 줄에 감사 훅이 본 사건 목록을 찍는다.

    `import`는 패키지를 import하기만 한다. `offline-arg`는 `offline=True`로 만든 생성기를,
    `offline-env`는 띄우는 쪽이 오프라인 환경 변수를 켜 준 채로 기본 인스턴스를 쓴다.
    `surface`는 공개 이름을 JSON 한 줄로 먼저 찍는다. 그 밖의 모드는 `import`와 같다.
    """
    mode = sys.argv[1]
    if mode == "offline-arg":
        exercise(macwinua.HeaderGenerator(offline=True))
    elif mode == "offline-env":
        exercise(macwinua.ua)
    elif mode == "surface":
        print(json.dumps(surface()))
    io_audit.report()
    return 0


if __name__ == "__main__":
    sys.exit(main())
