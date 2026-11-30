"""Check the Chrome value rules against expected values from the Chromium source and from real Chrome."""

import datetime
import json
from typing import Any

import pytest

from macwinua import _chrome
from tests._support import SERVING_FIXTURE

# A small hand-made schedule. Three majors become stable on Tuesdays two weeks apart. The fetch date is taken as 2030-01-01.
SMALL_SCHEDULE = _chrome.ReleaseSchedule(
    (
        (100, datetime.date(2030, 1, 8)),
        (101, datetime.date(2030, 1, 22)),
        (102, datetime.date(2030, 2, 5)),
    ),
    datetime.date(2030, 1, 1),
)
# A schedule whose last gap alone is four weeks. When a gap is longer than two weeks, as at year end, it checks that
# counting on does not start before the last entry.
UNEVEN_SCHEDULE = _chrome.ReleaseSchedule(
    (
        (100, datetime.date(2030, 1, 8)),
        (101, datetime.date(2030, 1, 22)),
        (102, datetime.date(2030, 2, 19)),
    ),
    datetime.date(2030, 1, 1),
)


@pytest.mark.parametrize(
    ("platform", "token"),
    [
        pytest.param("mac", "Macintosh; Intel Mac OS X 10_15_7", id="mac"),
        pytest.param("win", "Windows NT 10.0; Win64; x64", id="win"),
    ],
)
def test_r002_platform_token_matches_chromium_unified_platform(platform: _chrome.Platform, token: str) -> None:
    """R-002: The UA platform token is the fixed value from Chromium `GetUnifiedPlatform`.

    The major appears only in the product token.
    """
    user_agent = _chrome.user_agent(platform, 157)

    expected = f"Mozilla/5.0 ({token}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
    assert user_agent == expected, (
        f"{platform} UA differs from the value built from the Chromium source template and token: {user_agent}"
    )


def test_grease_brand_matches_chromium_unittest_vectors() -> None:
    """The GREASE brand and the three-brand list match the expected values in Chromium `user_agent_utils_unittest.cc`."""
    assert _chrome.grease_brand(84) == ("Not;A=Brand", "8"), f"GREASE brand for seed 84 differs: {_chrome.grease_brand(84)}"
    assert _chrome.grease_brand(86) == ("Not?A_Brand", "24"), f"GREASE brand for seed 86 differs: {_chrome.grease_brand(86)}"
    # The Chromium test puts "Totally A Brand" in the product brand slot. Here that slot is Google Chrome.
    assert _chrome.sec_ch_ua(84) == '"Not;A=Brand";v="8", "Chromium";v="84", "Google Chrome";v="84"', (
        f"brand list for seed 84 differs: {_chrome.sec_ch_ua(84)}"
    )


def test_grease_brand_uses_first_table_character_at_major_154() -> None:
    """A major that is a multiple of 11 uses the first two GREASE table characters (space and opening parenthesis).

    Worked out by hand for 154: 154 mod 11 is 0, mod 3 is 1 (version 99), and mod 6 is 4 (the GREASE brand goes last).
    """
    assert _chrome.grease_brand(154) == ("Not A(Brand", "99"), f"GREASE brand for major 154 differs: {_chrome.grease_brand(154)}"
    assert _chrome.sec_ch_ua(154) == '"Chromium";v="154", "Google Chrome";v="154", "Not A(Brand";v="99"', (
        f"sec-ch-ua for major 154 differs from the hand calculation: {_chrome.sec_ch_ua(154)}"
    )


@pytest.mark.parametrize(
    ("major", "expected"),
    [
        pytest.param(156, '"Not:A-Brand";v="8", "Chromium";v="156", "Google Chrome";v="156"', id="156"),
        pytest.param(157, '"Not-A.Brand";v="99", "Google Chrome";v="157", "Chromium";v="157"', id="157"),
        pytest.param(158, '"Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"', id="158"),
        pytest.param(159, '"Google Chrome";v="159", "Not/A)Brand";v="8", "Chromium";v="159"', id="159"),
        pytest.param(160, '"Chromium";v="160", "Google Chrome";v="160", "Not)A;Brand";v="99"', id="160"),
        pytest.param(161, '"Google Chrome";v="161", "Chromium";v="161", "Not;A=Brand";v="24"', id="161"),
    ],
)
def test_r003_sec_ch_ua_order_depends_on_major(major: int, expected: str) -> None:
    """R-003: Brand order and GREASE brand change with the major. Six consecutive majors use the six permutations once each.

    The expected values were worked out by hand from the Chromium source tables, and 158 matches a real Chrome capture.
    """
    assert _chrome.sec_ch_ua(major) == expected, (
        f"sec-ch-ua for major {major} differs from the hand calculation: {_chrome.sec_ch_ua(major)}"
    )


def test_navigation_header_names_and_order() -> None:
    """The navigation headers are the 13 that Chrome sends for an HTTP/2 top-level navigation, in the same order.

    The name casing is the form used over HTTP/1.1.
    """
    headers = _chrome.navigation_headers("mac", 158)

    assert list(headers) == [
        "sec-ch-ua",
        "sec-ch-ua-mobile",
        "sec-ch-ua-platform",
        "Upgrade-Insecure-Requests",
        "User-Agent",
        "Accept",
        "Sec-Fetch-Site",
        "Sec-Fetch-Mode",
        "Sec-Fetch-User",
        "Sec-Fetch-Dest",
        "Accept-Encoding",
        "Accept-Language",
        "Priority",
    ], f"navigation header names or order differ from Chrome: {list(headers)}"


def test_merge_headers_ignores_case() -> None:
    """Merging compares names case-insensitively.

    A matching header is replaced in place with the new name and value, and a header with a new name goes at the end.
    """
    base = {"User-Agent": "base UA", "Accept": "*/*", "Priority": "u=0, i"}

    merged = _chrome.merge_headers(base, {"ACCEPT": "text/html", "X-New": "1", "user-agent": "replaced UA"})

    assert list(merged.items()) == [
        ("user-agent", "replaced UA"),
        ("ACCEPT", "text/html"),
        ("Priority", "u=0, i"),
        ("X-New", "1"),
    ], f"merged header names, order, or values differ: {list(merged.items())}"
    assert base == {"User-Agent": "base UA", "Accept": "*/*", "Priority": "u=0, i"}, f"merge changed the base headers: {base}"


def test_merge_headers_collapses_extra_names_differing_only_in_case() -> None:
    """Two extra header names that differ only in case leave only the later one, even when the name is not a base header."""
    base = {"Accept": "*/*"}

    merged = _chrome.merge_headers(base, {"accept": "text/html", "X-Token": "first", "ACCEPT": "image/avif", "x-token": "second"})

    assert list(merged.items()) == [("ACCEPT", "image/avif"), ("x-token", "second")], (
        f"extra headers that differ only in case did not collapse to the later one: {list(merged.items())}"
    )


def test_release_schedule_estimate_before_first_entry() -> None:
    """Before the first major in the schedule becomes dominant, the estimate is the major just before it.

    It never counts further back.
    """
    day_before_majority = SMALL_SCHEDULE.current_major(datetime.date(2030, 1, 13))
    long_before = SMALL_SCHEDULE.current_major(datetime.date(2029, 6, 1))

    assert day_before_majority == 99, (
        f"estimate the day before the first major 100 becomes dominant is not 99: {day_before_majority}"
    )
    assert long_before == 99, f"estimate for a date long before the schedule is not 99: {long_before}"


@pytest.mark.parametrize(
    ("today", "major"),
    [
        # The last major 102 becomes stable on 02-05 and dominant six days later, on 02-11.
        # After that the estimate goes up one every 14 days.
        pytest.param(datetime.date(2030, 2, 11), 102, id="last-entry-majority-day"),
        pytest.param(datetime.date(2030, 2, 24), 102, id="13-days-later"),
        pytest.param(datetime.date(2030, 2, 25), 103, id="14-days-later"),
        pytest.param(datetime.date(2030, 3, 10), 103, id="27-days-later"),
        pytest.param(datetime.date(2030, 3, 11), 104, id="28-days-later"),
    ],
)
def test_release_schedule_extrapolates_14_days_past_end(today: datetime.date, major: int) -> None:
    """After the end of the schedule, the estimate counts up one major every two weeks from the last major."""
    estimated = SMALL_SCHEDULE.current_major(today)

    assert estimated == major, f"estimate for {today} differs (expected {major}): {estimated}"


@pytest.mark.parametrize(
    ("today", "major"),
    [
        # 101 becomes stable on 01-22 and the last major 102 four weeks later, on 02-19.
        # 102 becomes dominant six days later, on 02-25.
        pytest.param(datetime.date(2030, 2, 11), 101, id="14-days-into-long-gap"),
        pytest.param(datetime.date(2030, 2, 24), 101, id="day-before-last-entry-majority"),
        pytest.param(datetime.date(2030, 2, 25), 102, id="last-entry-majority-day"),
        pytest.param(datetime.date(2030, 3, 11), 103, id="14-days-past-last-entry"),
    ],
)
def test_release_schedule_extrapolates_only_from_last_entry(today: datetime.date, major: int) -> None:
    """Counting on every two weeks starts only after the last entry is dominant.

    In a long gap before that, the major from the schedule is used as is.
    """
    estimated = UNEVEN_SCHEDULE.current_major(today)

    assert estimated == major, f"estimate for {today} differs (expected {major}): {estimated}"


def test_release_schedule_lag_boundary_day() -> None:
    """A new major counts from six days after its stable date. Up to the day before, the estimate is the previous major."""
    fifth_day = SMALL_SCHEDULE.current_major(datetime.date(2030, 1, 27))
    sixth_day = SMALL_SCHEDULE.current_major(datetime.date(2030, 1, 28))

    assert fifth_day == 100, f"estimate five days after 101 became stable is not 100: {fifth_day}"
    assert sixth_day == 101, f"estimate six days after 101 became stable is not 101: {sixth_day}"


def test_allowed_majors_are_current_and_two_below() -> None:
    """The majors that can be requested are the current major and the two below it, three in all."""
    allowed = _chrome.allowed_majors(158)

    assert sorted(allowed) == [156, 157, 158], f"allowed majors for 158 are not 156, 157, 158: {allowed}"


def test_r022_dominant_major_ignores_early_stable() -> None:
    """R-022: The dominant major is decided by the rollout fractions, so the highest version does not win by itself.

    In the real response of 2026-11-29 it is 158. The highest version in the response is 159, an early stable released to
    only 0.5% of users. The fractions of the 158 releases add up by hand to 0.495 + 0.2475 + 0.2475 + 0.005 = 0.995.
    """
    entries = json.loads(SERVING_FIXTURE.read_text(encoding="utf-8"))["releases"]
    releases = [_chrome.ServingRelease.from_api(entry) for entry in entries]

    highest = max(release.major for release in releases)
    assert highest == 159, f"highest major in the fixture is not the early stable 159: {highest}"
    assert _chrome.dominant_major(releases) == 158, f"dominant major is not 158: {_chrome.dominant_major(releases)}"


def serving(major: int, fraction: float, group: int, *, pinnable: bool = False) -> _chrome.ServingRelease:
    """Build one serving release with a short call."""
    return _chrome.ServingRelease(major=major, fraction=fraction, fraction_group=group, pinnable=pinnable)


@pytest.mark.parametrize(
    "other",
    [
        pytest.param(serving(157, 1, 155, pinnable=True), id="pinnable-in-lower-group"),
        pytest.param(serving(157, 1, 156, pinnable=True), id="pinnable-in-same-group"),
        # Picking the group first would pick group 200, which holds only a pinnable release, and leave nothing.
        # Pinnable releases must be removed first.
        pytest.param(serving(157, 1, 200, pinnable=True), id="pinnable-in-higher-group"),
        pytest.param(serving(157, 1, 155), id="lower-group-not-pinnable"),
    ],
)
def test_dominant_major_ignores_pinnable_releases(other: _chrome.ServingRelease) -> None:
    """Releases for version pinning (pinnable) are dropped, then only the highest-numbered fraction group counts.

    Fractions are comparable only within one group, so adding them across groups gives a wrong result. In the real
    response of 2026-11-29, too, group 156, which serves regular users, had no pinnable release, and group 155 was a
    single pinnable release with fraction 1.
    """
    releases = [other, serving(158, 0.6, 156), serving(159, 0.4, 156)]

    major = _chrome.dominant_major(releases)

    assert major == 158, f"result is not 158, the largest fraction in group 156: {major}"


def entry(version: str, **fields: Any) -> dict[str, Any]:
    """Build one release item of an API response. Fields not given default to group 1 and not pinnable."""
    return {"version": version, "fractionGroup": "1", "pinnable": False, **fields}


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        # An item without a fraction goes to everyone (1). Reading it as 0 would pick 159, which has 0.9.
        pytest.param([entry("158.0.1.1"), entry("159.0.1.1", fraction=0.9)], 158, id="missing-fraction-is-one"),
        # The group number comes as a string or as an integer. As text, "9" is greater than "10", so 157 in group 9 would win.
        pytest.param(
            [
                entry("157.0.1.1", fraction=1, fractionGroup="9"),
                entry("158.0.1.1", fraction=0.75, fractionGroup=10),
                entry("159.0.1.1", fraction=0.25, fractionGroup="10"),
            ],
            158,
            id="string-and-int-group",
        ),
        pytest.param(
            [entry("158.0.1.1", fraction=0.5), entry("159.0.1.1", fraction=0.25), entry("159.0.1.2", fraction=0.25)],
            159,
            id="tie-prefers-higher-major",
        ),
        pytest.param([], None, id="empty"),
        pytest.param([entry("158.0.1.1", fraction=1, pinnable=True)], None, id="only-pinnable"),
        pytest.param([entry("158.0.1.1", fraction=0), entry("159.0.1.1", fraction=0)], None, id="zero-total"),
    ],
)
def test_dominant_major_edge_cases(entries: list[dict[str, Any]], expected: int | None) -> None:
    """Edge cases of the dominant major. It is `None` when undecidable, and the result does not depend on the item order."""
    releases = [_chrome.ServingRelease.from_api(item) for item in entries]

    in_order = _chrome.dominant_major(releases)
    reversed_order = _chrome.dominant_major(reversed(releases))

    assert in_order == expected, f"dominant major differs (expected {expected}): {in_order}"
    assert reversed_order == expected, (
        f"dominant major changes when the items are reversed (expected {expected}): {reversed_order}"
    )


@pytest.mark.parametrize(
    ("malformed", "named"),
    [
        pytest.param("158.0.1.1", "JSON object", id="not-an-object"),
        pytest.param({"fraction": 1, "fractionGroup": "1", "pinnable": False}, "version", id="version-missing"),
        pytest.param({"version": 158, "fractionGroup": "1", "pinnable": False}, "version", id="version-not-a-string"),
        pytest.param(entry("stable.0.1.1"), "version", id="version-without-major"),
        pytest.param(entry("10000.0.1.1"), "9999", id="major-over-9999"),
        # `isdigit()` also treats full-width digits as digits, and `int()` accepts them. The major accepts ASCII digits only.
        pytest.param(entry("\uff11\uff15\uff18.0.1.2"), "version", id="version-with-fullwidth-digits"),
        pytest.param(entry("158.0.1.1", fraction="0.5"), "release fraction must", id="fraction-is-a-string"),
        pytest.param(entry("158.0.1.1", fraction=True), "release fraction must", id="fraction-is-a-bool"),
        pytest.param(entry("158.0.1.1", fraction=-0.5), "release fraction must", id="fraction-below-zero"),
        pytest.param(entry("158.0.1.1", fraction=1.5), "release fraction must", id="fraction-above-one"),
        pytest.param(entry("158.0.1.1", fraction=float("nan")), "release fraction must", id="fraction-is-nan"),
        pytest.param(entry("158.0.1.1", fractionGroup=1.5), "fractionGroup", id="group-is-a-float"),
        pytest.param(entry("158.0.1.1", fractionGroup=True), "fractionGroup", id="group-is-a-bool"),
        pytest.param(entry("158.0.1.1", fractionGroup="stable"), "fractionGroup", id="group-is-not-a-number"),
        pytest.param(entry("158.0.1.1", pinnable="false"), "pinnable", id="pinnable-is-a-string"),
    ],
)
def test_rejects_malformed_release_entries(malformed: Any, named: str) -> None:
    """A release item with an unexpected shape is rejected, without guessing, by a `ValueError` that names what is wrong.

    It is not a `UAError`, because it is not a bad argument from the user. The caller catches this error and falls back to
    the schedule estimate.
    """
    with pytest.raises(ValueError) as caught:
        _chrome.ServingRelease.from_api(malformed)

    assert not isinstance(caught.value, _chrome.UAError), f"reported as a request argument error: {caught.value!r}"
    assert named in str(caught.value), f"error message does not name what is wrong ({named}): {caught.value}"


@pytest.mark.parametrize("major", [1, 9999])
def test_reads_release_major_at_range_edges(major: int) -> None:
    """The major accepts 1 through 9999. Both ends of the range are read as is."""
    release = _chrome.ServingRelease.from_api(entry(f"{major}.0.1.1"))

    assert release.major == major, f"major {major} at the edge of the range was not read as is: {release.major}"


class FixedLive:
    """Online fetch that always gives the same answer and counts how many times it was asked."""

    def __init__(self, major: int | None) -> None:
        self.major = major
        self.asked = 0

    def __call__(self) -> int | None:
        self.asked += 1
        return self.major


# R-066: The online fetch took a date it never used, and the test pinned that it was called with today's date.
def test_pick_major_uses_first_available_source() -> None:
    """When the online fetch answers, its major is used. When it does not know or there is none, the schedule estimate is."""
    # In the small schedule, 101 becomes stable on 01-22 and is dominant from 01-28. The estimate for 01-30 is 101.
    today = datetime.date(2030, 1, 30)
    known, unknown = FixedLive(105), FixedLive(None)

    picked = _chrome.pick_major(today, known, SMALL_SCHEDULE)
    estimated = _chrome.pick_major(today, unknown, SMALL_SCHEDULE)
    offline = _chrome.pick_major(today, None, SMALL_SCHEDULE)

    assert picked == 105, f"result is not 105 from the online fetch: {picked}"
    assert known.asked == 1, f"online fetch was not asked exactly once: {known.asked} times"
    assert estimated == 101, f"result is not the schedule estimate 101 when the online fetch does not know: {estimated}"
    assert unknown.asked == 1, f"online fetch that did not know was not asked exactly once: {unknown.asked} times"
    assert offline == 101, f"result is not the schedule estimate 101 without an online fetch: {offline}"
