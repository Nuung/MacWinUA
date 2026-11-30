"""Chrome이 보내는 값의 규칙과 요청 인자(플랫폼, 버전, 추가 헤더)를 받는 규칙. 네트워크, 파일, 시계를 쓰지 않는다."""

import bisect
import dataclasses
import datetime
from collections.abc import Callable, Iterable, Mapping
from typing import Literal, Self, get_args

Platform = Literal["mac", "win"]
PLATFORMS: tuple[Platform, ...] = get_args(Platform)


class UAError(ValueError):
    """요청 인자가 잘못됐을 때 내는 오류."""


# 플랫폼마다 달라지는 값은 이 표 하나에 둔다. 앞은 UA의 플랫폼 토큰이고 뒤는 `sec-ch-ua-platform`에 들어가는 이름이다.
# Chromium은 운영체제 버전과 상관없이 플랫폼마다 고정된 토큰을 보낸다(`GetUnifiedPlatform`, `GetPlatformForUAMetadata`).
# https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/components/embedder_support/user_agent_utils.cc
_PLATFORM_VALUES: dict[Platform, tuple[str, str]] = {
    "mac": ("Macintosh; Intel Mac OS X 10_15_7", '"macOS"'),
    "win": ("Windows NT 10.0; Win64; x64", '"Windows"'),
}


def user_agent(platform: Platform, major: int) -> str:
    """플랫폼과 메이저에 맞는 User-Agent 값을 돌려준다. 부 버전 아래는 Chrome처럼 0으로 채운다."""
    token, _ = _PLATFORM_VALUES[platform]
    return f"Mozilla/5.0 ({token}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"


# GREASE 브랜드의 글자와 버전, 브랜드 셋의 자리 순열은 Chromium 표를 그대로 옮겼다. 씨앗은 메이저다.
# (`GetGreasedUserAgentBrandVersion`, `GetRandomOrder`, 위와 같은 파일)
_GREASE_CHARACTERS = (" ", "(", ":", "-", ".", "/", ")", ";", "=", "?", "_")
_GREASE_VERSIONS = ("8", "99", "24")
_BRAND_ORDERS = ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0))


def grease_brand(major: int) -> tuple[str, str]:
    """실제 브랜드가 아닌 GREASE 브랜드의 이름과 버전을 돌려준다. 메이저마다 달라진다."""
    first = _GREASE_CHARACTERS[major % len(_GREASE_CHARACTERS)]
    second = _GREASE_CHARACTERS[(major + 1) % len(_GREASE_CHARACTERS)]
    return f"Not{first}A{second}Brand", _GREASE_VERSIONS[major % len(_GREASE_VERSIONS)]


def sec_ch_ua(major: int) -> str:
    """메이저에 맞는 `sec-ch-ua` 값을 돌려준다. 브랜드 셋의 순서도 메이저마다 달라진다."""
    brands = [grease_brand(major), ("Chromium", str(major)), ("Google Chrome", str(major))]
    ordered = list(brands)
    # 순열의 i번째 값은 i번째 브랜드가 갈 자리다(`ShuffleBrandList`).
    for brand, position in zip(brands, _BRAND_ORDERS[major % len(_BRAND_ORDERS)], strict=True):
        ordered[position] = brand
    return ", ".join(f'"{name}";v="{version}"' for name, version in ordered)


# 탐색 요청의 `Accept` 값이다(`kFrameAcceptHeaderValueWithJxl`에 서명 교환 접미사를 붙인 것).
# https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/content/common/content_constants_internal.h
_NAVIGATION_ACCEPT = (
    "text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,"
    "application/signed-exchange;v=b3;q=0.7"
)


def navigation_headers(platform: Platform, major: int) -> dict[str, str]:
    """사용자가 주소창에 입력한 최상위 탐색에 Chrome이 보내는 헤더를 보내는 순서대로 돌려준다.

    이름의 대소문자는 HTTP/1.1로 보낼 때의 꼴이고, 맨 끝의 `Priority`는 HTTP/2에서만 나간다.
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
    """기본 헤더에 추가 헤더를 얹은 새 사전을 돌려준다. 이름은 대소문자 없이 견준다.

    같은 이름이 있으면 그 자리에서 추가 헤더의 이름과 값으로 바꾸고, 없으면 끝에 붙인다.
    추가 헤더의 값이 빈 문자열이거나 공백뿐이면 그 이름의 헤더를 뺀다. 그런 값의 헤더는 내지 않는다.
    """
    merged = list(base.items())
    for name, value in extra.items():
        positions = [index for index, (existing, _) in enumerate(merged) if existing.lower() == name.lower()]
        if positions:
            merged[positions[0]] = (name, value)
        else:
            merged.append((name, value))
    return {name: value for name, value in merged if value.strip()}


# 새 메이저는 stable 날짜부터 조금씩 풀려 엿새쯤 뒤에 다수가 된다. 154부터 158까지 다섯 번의 배포 비율 이력에서 쟀다.
# https://versionhistory.googleapis.com/v1/chrome/platforms/win64/channels/stable/versions/all/releases
_MAJORITY_LAG = datetime.timedelta(days=6)
# Chrome 153부터 메이저는 두 주마다 나온다. 일정표가 끝난 뒤의 날짜는 이 주기로 이어 센다.
# https://developer.chrome.com/blog/chrome-two-week-release
_RELEASE_CADENCE = datetime.timedelta(days=14)
# 일정을 받아 둔 날부터 이 기간 안에는 일정표가 실제 출시와 맞아 추정이 1 넘게 틀리지 않는다고 본다.
# 일정표 끝까지로 잡으면 먼 앞날의 예상 날짜까지 믿게 되므로 받아 둔 날에서 가까운 기간으로 좁힌다.
_SCHEDULE_TRUSTED_FOR = datetime.timedelta(days=180)
# 그 기간에 다른 출처의 메이저가 추정과 이보다 크게 다르면 그 출처를 믿지 않는다. 일정 갱신 도구도 이 기준을 쓴다.
MAX_MAJOR_GAP = 1


@dataclasses.dataclass(frozen=True, slots=True)
class ReleaseSchedule:
    """Chrome stable 출시 일정. 메이저와 stable 날짜의 쌍을 날짜가 이른 것부터 가지고, 그 일정을 받아 둔 날짜를 함께 가진다."""

    _entries: tuple[tuple[int, datetime.date], ...]
    _generated_on: datetime.date

    def current_major(self, today: datetime.date) -> int:
        """오늘 사용자 다수가 쓰는 메이저를 어림한다. stable이 되고 엿새가 지난 메이저 가운데 가장 늦은 것이다.

        일정표의 첫 메이저도 아직 다수가 아닌 날짜에는 그 바로 앞 메이저를 돌려주고,
        일정표가 끝난 뒤의 날짜에는 끝 메이저에서 두 주마다 하나씩 올려 센다.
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
        """다른 출처가 알려 준 메이저를 믿지 않을 때 참이다.

        오늘이 일정을 받아 둔 날부터 180일 안인데 그 메이저가 추정과 2 이상 다른 경우다.
        받아 둔 날보다 앞선 날짜나 기간이 지난 날짜에는 일정이 맞는다고 볼 근거가 없어 다른 출처를 그대로 믿는다.
        """
        fresh = self._generated_on <= today <= self._generated_on + _SCHEDULE_TRUSTED_FOR
        return fresh and abs(major - self.current_major(today)) > MAX_MAJOR_GAP


# 받아들이는 메이저의 범위다. 밖의 값은 API나 캐시에서 왔어도 버린다. 수천 자리 메이저로 터무니없이 긴 UA가 나오는 것을 막는다.
PLAUSIBLE_MAJORS = range(1, 10_000)


@dataclasses.dataclass(frozen=True, slots=True)
class ServingRelease:
    """Version History API가 알려 주는, 지금 배포 중인 release 하나."""

    major: int
    fraction: float
    fraction_group: int
    pinnable: bool

    @classmethod
    def from_api(cls, entry: object) -> Self:
        """API 응답의 `releases` 항목 하나를 읽는다.

        메이저는 버전 문자열의 첫 마디이고 1부터 9999까지만 받는다.
        비율이 없으면 모두가 받는다는 뜻이라 1이고, 그룹 번호는 문자열로도 정수로도 온다.
        항목의 모양이 기대와 다르면 어림해 읽지 않고 까닭을 알리는 `ValueError`를 낸다.
        """
        if not isinstance(entry, Mapping):
            raise ValueError(f"release entry must be a JSON object, got {entry!r} ({type(entry).__name__})")
        version = entry.get("version")
        head = version.partition(".")[0] if isinstance(version, str) else ""
        if not (head.isascii() and head.isdigit()):
            raise ValueError(f"release version must be a string that starts with a major number, got {version!r}")
        if int(head) not in PLAUSIBLE_MAJORS:
            raise ValueError(f"release major must be between 1 and {PLAUSIBLE_MAJORS[-1]}, got {version!r}")
        fraction = entry.get("fraction", 1)
        # 불 값은 정수의 하위 타입이라 따로 거른다. NaN은 어느 비교도 참이 아니라서 범위 검사에 걸린다.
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
        return cls(major=int(head), fraction=fraction, fraction_group=group, pinnable=pinnable)


def dominant_major(releases: Iterable[ServingRelease]) -> int | None:
    """배포 중인 release 가운데 가장 많은 사용자가 받는 메이저를 돌려준다. 정할 수 없으면 `None`이다.

    메이저마다 배포 비율을 더해 합이 가장 큰 메이저를 고르고, 합이 같으면 큰 메이저를 고른다.
    가장 높은 버전은 극소수에게만 먼저 풀린 것일 수 있어 버전 순서로는 정하지 않는다.
    버전 고정용으로 따로 제공하는(pinnable) release는 먼저 빼고, 남은 것 가운데 번호가 가장 큰 비율 그룹만 본다.
    비율은 같은 그룹 안에서만 견줄 수 있고, 2026-11-29에 잰 응답에서 일반 사용자에게 가는 그룹이 그 그룹이었다.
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
    """온라인 조회를 받았으면 먼저 물어 그 답의 메이저를 돌려준다. 조회가 없거나 모른다고 하면 출시 일정으로 어림한다.

    `live`는 지금 사용자 다수가 쓰는 메이저를 알려 주고, 모르면 `None`을 돌려주는 함수다. 일정은 늘 답을 낸다.
    """
    major = None if live is None else live()
    return schedule.current_major(today) if major is None else major


def check_platform(platform: object) -> Platform:
    """요청한 플랫폼이 `mac`이나 `win`이면 그대로 돌려주고, 아니면 받는 값을 알리는 `UAError`를 낸다."""
    for known in PLATFORMS:
        if platform == known:
            return known
    raise UAError(f"platform must be one of {', '.join(PLATFORMS)}, got {platform!r}")


def allowed_majors(current: int) -> tuple[int, int, int]:
    """현재 메이저가 주어졌을 때 요청할 수 있는 메이저를 돌려준다. 현재 메이저와 그 아래 둘이다."""
    return (current, current - 1, current - 2)


def check_version_type(version: object) -> int:
    """요청한 버전이 정수이면 그대로 돌려주고, 아니면 까닭을 알리는 `UAError`를 낸다. 현재 메이저 없이 할 수 있는 검사다."""
    # 불 값은 정수의 하위 타입이라 따로 거른다.
    if isinstance(version, bool) or not isinstance(version, int):
        raise UAError(f"version must be an integer, got {version!r} ({type(version).__name__})")
    return version


def check_version(version: int, current: int) -> int:
    """요청한 버전이 허용 범위 안이면 그대로 돌려주고, 아니면 쓸 수 있는 값을 알리는 `UAError`를 낸다."""
    allowed = allowed_majors(current)
    if version not in allowed:
        raise UAError(
            f"version must be one of {', '.join(map(str, allowed))} (today's major and the two below it), got {version!r}"
        )
    return version


# 헤더 이름에 쓸 수 있는 글자다(RFC 9110의 token). 공백, 콜론, 제어 문자, ASCII 밖의 글자는 들지 않는다.
# https://www.rfc-editor.org/rfc/rfc9110#name-tokens
_TOKEN_CHARACTERS = frozenset("!#$%&'*+-.^_`|~0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
# 헤더 값에 있으면 안 되는 제어 문자다. 0x00부터 0x1F까지에서 탭을 빼고 0x7F를 더했다. 줄바꿈과 NUL도 여기 든다.
_VALUE_CONTROL_CHARACTERS = (frozenset(map(chr, range(0x20))) - {"\t"}) | {"\x7f"}


def check_extra_headers(extra_headers: object) -> dict[str, str]:
    """요청한 추가 헤더가 이름과 값이 문자열인 매핑이면 그 복사본을 돌려주고, 아니면 까닭을 알리는 `UAError`를 낸다.

    이름은 비어 있거나 공백뿐이면 안 된다. 비어 있거나 공백뿐인 값은 그 이름의 헤더를 빼라는 뜻이라 받는다.
    이름은 token 글자로만 이루어져야 하고, 값에는 탭 말고 제어 문자가 있으면 안 된다.
    줄바꿈이나 콜론 같은 문자가 끼면 받는 쪽에서 다른 헤더 줄로 읽힐 수 있기 때문이다.
    매핑은 한 번만 읽어 복사해 두고 그 복사본을 검사한다. 검사한 뒤에 바뀐 값이 헤더로 나가지 않게 한다.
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
