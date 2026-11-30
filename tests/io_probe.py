"""Probe that uses the public entry points in a new process and reports the network and file events the audit hook saw meanwhile.

Run it from the repository root with `python -B -m tests.io_probe <mode>`. The file name does not match the collection rule, so it
is not collected as a test.
The audit hook must be installed before `macwinua`, so the order of the imports below matters.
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
    """Build User-Agent strings and headers several times for both platforms and three majors.

    Versions are counted from the major found in the first call. A `UAError` for a version that falls out of range because today's
    major changed afterward is ignored.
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
    """Collect and return the names the package exposes."""
    return {
        "names": sorted(name for name in dir(macwinua) if not name.startswith("_")),
        "all": sorted(macwinua.__all__),
        "generator_attributes": sorted(name for name in dir(macwinua.HeaderGenerator) if not name.startswith("_")),
        "ua_is_generator": isinstance(macwinua.ua, macwinua.HeaderGenerator),
        "error_is_value_error": issubclass(macwinua.UAError, ValueError),
    }


def main() -> int:
    """Run the mode given as an argument and print the list of events the audit hook saw on the last line.

    `import` only imports the package. `offline-arg` uses a generator created with `offline=True`,
    and `offline-env` uses the default instance with the launcher having set the offline environment variable.
    `surface` first prints the public names as one JSON line. Any other mode behaves like `import`.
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
