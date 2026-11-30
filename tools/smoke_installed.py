"""설치한 배포물을 새 환경에서 써 보는 스모크 검사. 저장소의 소스가 아니라 설치본을 적재했는지부터 본다.

쓰는 법(배포물마다, 저장소 루트에서):
    uv run --isolated --no-project --with dist/<배포물> python -I tools/smoke_installed.py
`-I`를 빼면 저장소의 패키지가 적재될 수 있다. 그때는 검사하지 않고 3으로 끝난다.
"""

import os
import pathlib
import re
import sys
from typing import Literal

import macwinua

ROOT = pathlib.Path(__file__).resolve().parent.parent
# 저장소 안의 패키지를 적재했을 때의 종료 코드다. 도구 파일이 없을 때 Python이 내는 2와 다르게 둔다.
LOADED_FROM_REPOSITORY = 3
PUBLIC_NAMES = ["HeaderGenerator", "UAError", "ua"]
# 플랫폼마다 Chrome이 보내는 User-Agent의 꼴이다. 메이저 자리만 숫자로 두고 나머지는 글자 그대로다.
USER_AGENT_PATTERNS: dict[Literal["mac", "win"], re.Pattern[str]] = {
    "mac": re.compile(
        r"Mozilla/5\.0 \(Macintosh; Intel Mac OS X 10_15_7\) AppleWebKit/537\.36 \(KHTML, like Gecko\) "
        r"Chrome/\d+\.0\.0\.0 Safari/537\.36"
    ),
    "win": re.compile(
        r"Mozilla/5\.0 \(Windows NT 10\.0; Win64; x64\) AppleWebKit/537\.36 \(KHTML, like Gecko\) "
        r"Chrome/\d+\.0\.0\.0 Safari/537\.36"
    ),
}


def main() -> int:
    """설치본의 적재 위치, 공개 이름, 버전, 두 플랫폼의 User-Agent를 확인해 찍는다. 어긋나면 까닭을 알리고 1로 끝난다."""
    location = pathlib.Path(macwinua.__file__).resolve()
    if location.is_relative_to(ROOT):
        print(
            f"Loaded from inside the repository: {location}. Run with python -I to test the installed package.", file=sys.stderr
        )
        return LOADED_FROM_REPOSITORY
    # 네트워크와 파일 캐시를 쓰지 않게 한다. 패키지는 메이저를 정할 때마다 이 변수를 읽는다.
    os.environ["MACWINUA_OFFLINE"] = "1"
    problems: list[str] = []
    names = sorted(name for name in dir(macwinua) if not name.startswith("_"))
    if names != PUBLIC_NAMES or sorted(macwinua.__all__) != PUBLIC_NAMES:
        problems.append(f"public names are not {PUBLIC_NAMES}: {names}, __all__ {sorted(macwinua.__all__)}")
    print(f"Loaded from: {location}")
    print(f"Version: {macwinua.__version__}")
    # 설치본에는 늘 배포 정보가 있다. `0+unknown`은 패키지가 배포 정보를 찾지 못했을 때 내는 대체 버전이다.
    if macwinua.__version__ == "0+unknown":
        problems.append(f"fallback version, the distribution metadata was not found: {macwinua.__version__}")
    for platform, pattern in USER_AGENT_PATTERNS.items():
        user_agent = macwinua.ua.user_agent(platform)
        print(f"{platform} User-Agent: {user_agent}")
        if not pattern.fullmatch(user_agent):
            problems.append(f"{platform} User-Agent has the wrong shape: {user_agent}")
    if problems:
        print("Installed-package smoke check failed:\n" + "\n".join(problems), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
