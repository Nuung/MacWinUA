"""Smoke-check a built distribution installed in a fresh environment.

First confirm the installed copy was loaded, not the repository source.

Usage (once per distribution, from the repository root):
    uv run --isolated --no-project --with dist/<distribution> python -I tools/smoke_installed.py
Without `-I`, the repository package can be loaded. Then the tool checks nothing and exits with 3.
"""

import os
import pathlib
import re
import sys
from typing import Literal

import macwinua

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Exit code when the package was loaded from inside the repository.
# It differs from the 2 that Python returns when the tool file is missing.
LOADED_FROM_REPOSITORY = 3
PUBLIC_NAMES = ["HeaderGenerator", "UAError", "ua"]
# The User-Agent shape Chrome sends on each platform. Only the major position is a number pattern; the rest is literal.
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
    """Check and print the installed package's load location, public names, version, and the User-Agent for both platforms.

    On a mismatch, report the reasons and exit with 1.
    """
    location = pathlib.Path(macwinua.__file__).resolve()
    if location.is_relative_to(ROOT):
        print(
            f"Loaded from inside the repository: {location}. Run with python -I to test the installed package.", file=sys.stderr
        )
        return LOADED_FROM_REPOSITORY
    # Turn off the network and the cache file. The package reads this variable each time it picks a major.
    os.environ["MACWINUA_OFFLINE"] = "1"
    problems: list[str] = []
    names = sorted(name for name in dir(macwinua) if not name.startswith("_"))
    if names != PUBLIC_NAMES or sorted(macwinua.__all__) != PUBLIC_NAMES:
        problems.append(f"public names are not {PUBLIC_NAMES}: {names}, __all__ {sorted(macwinua.__all__)}")
    print(f"Loaded from: {location}")
    print(f"Version: {macwinua.__version__}")
    # An installed package always has distribution metadata.
    # `0+unknown` is the fallback version the package reports when it finds none.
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
