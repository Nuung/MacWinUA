"""Rules for the values Chrome sends and for checking request arguments (platform, version, extra headers).

This module uses no network, no files, and no clock.
"""

import bisect
import dataclasses
import datetime
from collections.abc import Callable, Iterable, Mapping
from typing import Literal, Self, get_args

Platform = Literal["mac", "win"]
PLATFORMS: tuple[Platform, ...] = get_args(Platform)


class UAError(ValueError):
    """Error raised when a request argument is invalid."""


# Values that differ by platform live in this one table: the UA platform token, then the name sent in `sec-ch-ua-platform`.
# Chromium sends a fixed token per platform, whatever the OS version (`GetUnifiedPlatform`, `GetPlatformForUAMetadata`).
# https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/components/embedder_support/user_agent_utils.cc
_PLATFORM_VALUES: dict[Platform, tuple[str, str]] = {
    "mac": ("Macintosh; Intel Mac OS X 10_15_7", '"macOS"'),
    "win": ("Windows NT 10.0; Win64; x64", '"Windows"'),
}


def user_agent(platform: Platform, major: int) -> str:
    """Return the User-Agent value for the platform and major. Like Chrome, it sets every part after the major to 0."""
    token, _ = _PLATFORM_VALUES[platform]
    return f"Mozilla/5.0 ({token}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"


# The GREASE brand characters and versions and the position permutations of the three brands are copied from the Chromium
# tables. The seed is the major (`GetGreasedUserAgentBrandVersion`, `GetRandomOrder`, in the same file as above).
_GREASE_CHARACTERS = (" ", "(", ":", "-", ".", "/", ")", ";", "=", "?", "_")
_GREASE_VERSIONS = ("8", "99", "24")
_BRAND_ORDERS = ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0))


def grease_brand(major: int) -> tuple[str, str]:
    """Return the name and version of the GREASE brand, which is not a real brand. Both change with the major."""
    first = _GREASE_CHARACTERS[major % len(_GREASE_CHARACTERS)]
    second = _GREASE_CHARACTERS[(major + 1) % len(_GREASE_CHARACTERS)]
    return f"Not{first}A{second}Brand", _GREASE_VERSIONS[major % len(_GREASE_VERSIONS)]


def sec_ch_ua(major: int) -> str:
    """Return the `sec-ch-ua` value for the major. The order of the three brands also changes with the major."""
    brands = [grease_brand(major), ("Chromium", str(major)), ("Google Chrome", str(major))]
    ordered = list(brands)
    # The i-th value of the permutation is the position the i-th brand goes to (`ShuffleBrandList`).
    for brand, position in zip(brands, _BRAND_ORDERS[major % len(_BRAND_ORDERS)], strict=True):
        ordered[position] = brand
    return ", ".join(f'"{name}";v="{version}"' for name, version in ordered)


# The `Accept` value of a navigation request (`kFrameAcceptHeaderValueWithJxl` with the signed exchange suffix appended).
# https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/content/common/content_constants_internal.h
_NAVIGATION_ACCEPT = (
    "text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,"
    "application/signed-exchange;v=b3;q=0.7"
)


def navigation_headers(platform: Platform, major: int) -> dict[str, str]:
    """Return the headers Chrome sends for a top-level navigation the user typed into the address bar, in Chrome's order.

    The name casing is the form used over HTTP/1.1. The last header, `Priority`, is sent only over HTTP/2.
    """
    _, client_hint_platform = _PLATFORM_VALUES[platform]
    return {
        "sec-ch-ua": sec_ch_ua(major),
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": client_hint_platform,
        "Upgrade-Insecure-Requests": "1",
        "User-Agent": user_agent(platform, major),
        "Accept": _NAVIGATION_ACCEPT,
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-User": "?1",
        "Sec-Fetch-Dest": "document",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Accept-Language": "en-US,en;q=0.9",
        "Priority": "u=0, i",
    }


def merge_headers(base: Mapping[str, str], extra: Mapping[str, str]) -> dict[str, str]:
    """Return a new dict with the extra headers laid over the base headers. Names are compared case-insensitively.

    When the name already exists, the extra header's name and value replace it in place. Otherwise the header goes at the end.
    When an extra header's value is an empty string or only whitespace, the header with that name is removed.
    A header with such a value is never emitted.
    """
    merged = list(base.items())
    for name, value in extra.items():
        positions = [index for index, (existing, _) in enumerate(merged) if existing.lower() == name.lower()]
        if positions:
            merged[positions[0]] = (name, value)
        else:
            merged.append((name, value))
    return {name: value for name, value in merged if value.strip()}


# A new major rolls out gradually from its stable date and reaches most users about six days later.
# This was measured from the rollout fraction history of five releases, 154 through 158.
# https://versionhistory.googleapis.com/v1/chrome/platforms/win64/channels/stable/versions/all/releases
_MAJORITY_LAG = datetime.timedelta(days=6)
# Since Chrome 153 a new major ships every two weeks. Dates after the end of the schedule are counted on at this cadence.
# https://developer.chrome.com/blog/chrome-two-week-release
_RELEASE_CADENCE = datetime.timedelta(days=14)
# Within this period from the date the schedule was fetched, the schedule is taken to match real releases, so the estimate
# is off by at most 1. Trusting it up to the end of the schedule would also trust projected dates far in the future, so the
# period stays close to the fetch date.
_SCHEDULE_TRUSTED_FOR = datetime.timedelta(days=180)
# During that period, a major from another source that differs from the estimate by more than this is not trusted.
# The schedule update tool uses the same limit.
MAX_MAJOR_GAP = 1


@dataclasses.dataclass(frozen=True, slots=True)
class ReleaseSchedule:
    """Chrome stable release schedule: (major, stable date) pairs from the earliest date, plus the date it was fetched."""

    _entries: tuple[tuple[int, datetime.date], ...]
    _generated_on: datetime.date

    def current_major(self, today: datetime.date) -> int:
        """Estimate the major most users run today: the latest major that became stable at least six days ago.

        On a date when even the first major in the schedule is not dominant yet, it returns the major just before it.
        On a date after the end of the schedule, it counts up one major every two weeks from the last major.
        """
        effective = today - _MAJORITY_LAG
        latest = bisect.bisect_right(self._entries, effective, key=lambda entry: entry[1]) - 1
        if latest < 0:
            return self._entries[0][0] - 1
        major, stable_date = self._entries[latest]
        if latest == len(self._entries) - 1:
            return major + (effective - stable_date) // _RELEASE_CADENCE
        return major

    def distrusts(self, major: int, today: datetime.date) -> bool:
        """Return True when a major reported by another source is not to be trusted.

        That is the case when today is within 180 days from the date the schedule was fetched and the major differs from
        the estimate by 2 or more. Before the fetch date, or after that period, there is no ground to assume the schedule is
        right, so the other source is trusted as is.
        """
        fresh = self._generated_on <= today <= self._generated_on + _SCHEDULE_TRUSTED_FOR
        return fresh and abs(major - self.current_major(today)) > MAX_MAJOR_GAP


# The range of accepted majors. A value outside it is dropped even when it comes from the API or the cache.
# This stops a major with thousands of digits from producing an absurdly long UA.
PLAUSIBLE_MAJORS = range(1, 10_000)


@dataclasses.dataclass(frozen=True, slots=True)
class ServingRelease:
    """One release that the Version History API reports as currently serving."""

    major: int
    fraction: float
    fraction_group: int
    pinnable: bool

    @classmethod
    def from_api(cls, entry: object) -> Self:
        """Read one item of the `releases` list in an API response.

        The major is the first part of the version string, and only 1 through 9999 is accepted.
        A missing fraction means everyone gets the release, so it is 1. The group number comes as a string or as an integer.
        When the item does not have the expected shape, it raises a `ValueError` that says why instead of guessing.
        """
        if not isinstance(entry, Mapping):
            raise ValueError(f"release entry must be a JSON object, got {entry!r} ({type(entry).__name__})")
        version = entry.get("version")
        head = version.partition(".")[0] if isinstance(version, str) else ""
        if not (head.isascii() and head.isdigit()):
            raise ValueError(f"release version must be a string that starts with a major number, got {version!r}")
        major = int(head)
        if major not in PLAUSIBLE_MAJORS:
            raise ValueError(f"release major must be between 1 and {PLAUSIBLE_MAJORS[-1]}, got {version!r}")
        fraction = entry.get("fraction", 1)
        # A bool is a subtype of int, so it is rejected separately. NaN fails the range check because every comparison
        # with it is false.
        if isinstance(fraction, bool) or not isinstance(fraction, int | float) or not 0 <= fraction <= 1:
            raise ValueError(f"release fraction must be a number from 0 to 1, got {fraction!r} ({type(fraction).__name__})")
        group = entry.get("fractionGroup")
        if isinstance(group, str) and group.isascii() and group.isdigit():
            group = int(group)
        if isinstance(group, bool) or not isinstance(group, int):
            raise ValueError(
                f"release fractionGroup must be an integer or a string of digits, got {group!r} ({type(group).__name__})"
            )
        pinnable = entry.get("pinnable")
        if not isinstance(pinnable, bool):
            raise ValueError(f"release pinnable must be a bool, got {pinnable!r} ({type(pinnable).__name__})")
        return cls(major=major, fraction=fraction, fraction_group=group, pinnable=pinnable)


def dominant_major(releases: Iterable[ServingRelease]) -> int | None:
    """Return the major that most users receive among the serving releases, or `None` when it cannot be determined.

    It adds up the rollout fractions per major and picks the major with the largest sum. On a tie it picks the higher major.
    It does not go by version order, because the highest version may have been released early to very few users.
    Releases offered separately for version pinning (pinnable) are removed first, and of the rest only the fraction group
    with the highest number counts. Fractions are comparable only within one group, and in the response measured on
    2026-11-29 that group was the one serving regular users.
    """
    candidates = [release for release in releases if not release.pinnable]
    if not candidates:
        return None
    group = max(release.fraction_group for release in candidates)
    totals: dict[int, float] = {}
    for release in candidates:
        if release.fraction_group == group:
            totals[release.major] = totals.get(release.major, 0) + release.fraction
    total, major = max((total, major) for major, total in totals.items())
    return major if total > 0 else None


def pick_major(today: datetime.date, live: Callable[[], int | None] | None, schedule: ReleaseSchedule) -> int:
    """Ask the online fetch first, when there is one, and return its major. Without a fetch or an answer, use the schedule.

    `live` is a function that returns the major most users run now, or `None` when it does not know.
    The schedule always has an answer.
    """
    major = None if live is None else live()
    return schedule.current_major(today) if major is None else major


def check_platform(platform: object) -> Platform:
    """Return the requested platform when it is `mac` or `win`, otherwise raise a `UAError` that lists the allowed values."""
    for known in PLATFORMS:
        if platform == known:
            return known
    raise UAError(f"platform must be one of {', '.join(PLATFORMS)}, got {platform!r}")


def allowed_majors(current: int) -> tuple[int, int, int]:
    """Return the majors that can be requested for the given current major: the current major and the two below it."""
    return (current, current - 1, current - 2)


def check_version_type(version: object) -> int:
    """Return the requested version when it is an integer, otherwise raise a `UAError` that says why.

    This check does not need the current major.
    """
    # A bool is a subtype of int, so it is rejected separately.
    if isinstance(version, bool) or not isinstance(version, int):
        raise UAError(f"version must be an integer, got {version!r} ({type(version).__name__})")
    return version


def check_version(version: int, current: int) -> int:
    """Return the requested version when it is in the allowed range, otherwise raise a `UAError` that lists the allowed values."""
    allowed = allowed_majors(current)
    if version not in allowed:
        raise UAError(
            f"version must be one of {', '.join(map(str, allowed))} (today's major and the two below it), got {version!r}"
        )
    return version


# Characters allowed in a header name (a token in RFC 9110). Spaces, colons, control characters, and non-ASCII characters
# are not among them.
# https://www.rfc-editor.org/rfc/rfc9110#name-tokens
_TOKEN_CHARACTERS = frozenset("!#$%&'*+-.^_`|~0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
# Control characters not allowed in a header value: 0x00 through 0x1F without the tab, plus 0x7F. Line breaks and NUL are
# among them.
_VALUE_CONTROL_CHARACTERS = (frozenset(map(chr, range(0x20))) - {"\t"}) | {"\x7f"}


def check_extra_headers(extra_headers: object) -> dict[str, str]:
    """Return a copy of the extra headers when they map string names to string values, otherwise raise a `UAError` saying why.

    A name must not be empty or only whitespace. An empty or whitespace-only value is accepted, because it means "remove the
    header with this name".
    A name must consist of token characters only, and a value must not contain control characters other than the tab.
    The reason is that a character such as a line break or a colon can make the receiver read part of it as another header line.
    The mapping is read once into a copy, and the copy is what gets checked. A value changed after the check never goes out as
    a header.
    """
    if not isinstance(extra_headers, Mapping):
        kind = type(extra_headers).__name__
        raise UAError(f"extra_headers must be a mapping of string names to string values, got {extra_headers!r} ({kind})")
    copied = dict(extra_headers)
    for name, value in copied.items():
        if not isinstance(name, str):
            raise UAError(f"extra_headers names must be strings, got {name!r} ({type(name).__name__})")
        if not name.strip():
            raise UAError(f"extra_headers names must not be empty or only whitespace, got {name!r}")
        if not _TOKEN_CHARACTERS.issuperset(name):
            raise UAError(
                "extra_headers names may contain only ASCII letters, digits, and !#$%&'*+-.^_`|~ "
                f"(characters such as spaces, colons, or line breaks are not allowed), got {name!r}"
            )
        if not isinstance(value, str):
            raise UAError(f"extra_headers value for {name!r} must be a string, got {value!r} ({type(value).__name__})")
        if not _VALUE_CONTROL_CHARACTERS.isdisjoint(value):
            raise UAError(
                f"extra_headers value for {name!r} must not contain control characters such as line breaks "
                f"(tab is allowed), got {value!r}"
            )
    return copied
