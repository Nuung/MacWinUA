"""Chromium Dash의 Chrome 출시 일정으로 패키지에 넣을 일정 모듈을 만든다.

쓰기 전에 새 일정으로 어림한 오늘의 메이저를 Version History API의 다수 메이저와 견주어, 1 넘게 벌어지면 쓰지 않고 멈춘다.

쓰는 법:
    uv run python tools/update_release_data.py
    uv run python tools/update_release_data.py --from-file tests/data/chromiumdash-schedule-2026-11-29.json
"""

import argparse
import datetime
import http.client
import itertools
import json
import pathlib
import sys
import urllib.error
import urllib.request

from macwinua import _adapters, _chrome

DASH_URL = "https://chromiumdash.appspot.com/fetch_milestone_schedule?offset=-10&n=50"
OUTPUT = pathlib.Path(__file__).resolve().parent.parent / "macwinua" / "_release_schedule.py"
# Dash 응답을 기다리는 시간(초).
FETCH_TIMEOUT_SECONDS = 30.0
# Dash 응답은 이 바이트 수까지만 읽고, 넘으면 쓰지 않고 멈춘다. 2026-11-29에 받은 응답은 6 KiB쯤이었다.
MAX_DASH_RESPONSE_BYTES = 1024 * 1024


def _today() -> datetime.date:
    """오늘 날짜를 UTC로 돌려준다. 시험이 바꿔 끼울 수 있게 부를 때마다 모듈 전역에서 찾는다."""
    return datetime.datetime.now(datetime.UTC).date()


def extract_schedule(payload: object) -> list[tuple[int, datetime.date]]:
    """Dash 응답의 마일스톤마다 메이저 번호와 stable 날짜만 뽑는다.

    응답이 `mstones` 목록을 가진 객체가 아니거나, 항목이 `stable_date` 글자를 가진 객체가 아니거나,
    메이저가 정수가 아니면 `ValueError`를 낸다.
    """
    milestones = payload.get("mstones") if isinstance(payload, dict) else None
    if not isinstance(milestones, list):
        raise ValueError(f"Dash 자료가 mstones 목록을 가진 객체가 아님: {type(payload).__name__}")
    schedule: list[tuple[int, datetime.date]] = []
    for milestone in milestones:
        if not isinstance(milestone, dict) or not isinstance(milestone.get("stable_date"), str):
            raise ValueError(f"Dash 자료의 마일스톤이 stable_date 글자를 가진 객체가 아님: {milestone!r}")
        major = milestone.get("mstone")
        # 불 값은 정수의 하위 타입이라 따로 거른다.
        if isinstance(major, bool) or not isinstance(major, int):
            raise ValueError(f"Dash 자료의 mstone이 정수가 아님: {major!r} ({type(major).__name__})")
        schedule.append((major, datetime.datetime.fromisoformat(milestone["stable_date"]).date()))
    return schedule


def schedule_violations(schedule: list[tuple[int, datetime.date]]) -> list[str]:
    """일정이 비었거나, 메이저가 1씩 늘지 않거나, 날짜가 늘지 않는 곳을 사유로 돌려준다. 문제가 없으면 빈 목록이다."""
    if not schedule:
        return ["일정에 항목이 없음"]
    return [
        f"{major}({stable_date}) 다음이 {next_major}({next_date})"
        for (major, stable_date), (next_major, next_date) in itertools.pairwise(schedule)
        if next_major != major + 1 or next_date <= stable_date
    ]


def estimate_gap_violation(estimate: int, live: int | None, today: datetime.date) -> str | None:
    """새 일정으로 어림한 오늘의 메이저를 Version History API의 다수 메이저와 견준다.

    둘이 1 넘게 벌어지거나 API 응답으로 다수 메이저를 정하지 못해 `live`가 `None`이면 사유를 돌려준다. 문제가 없으면 `None`이다.
    """
    if live is None:
        return f"API 응답으로 다수 메이저를 정하지 못해 {today}의 추정 메이저 {estimate}와 견줄 수 없음"
    # 패키지가 온라인 값을 믿지 않는 기준과 같은 기준으로 견준다.
    if abs(live - estimate) > _chrome.MAX_TRUSTED_GAP:
        return f"{today}의 추정 메이저 {estimate}와 API의 다수 메이저 {live}의 차이가 {_chrome.MAX_TRUSTED_GAP}을 넘음"
    return None


def render_module(schedule: list[tuple[int, datetime.date]], *, generated_on: datetime.date) -> str:
    """일정과 만든 날짜를 담은 Python 모듈 글을 돌려준다. 같은 입력이면 글자까지 같다."""
    lines = [
        '"""Chromium Dash에서 받은 Chrome stable 출시 일정. `tools/update_release_data.py`가 만들며 손으로 고치지 않는다."""',
        "",
        "import datetime",
        "",
        f"GENERATED_ON = {generated_on!r}",
        "SCHEDULE: tuple[tuple[int, datetime.date], ...] = (",
        # 정수의 하위 타입이 글자로 다르게 바뀌어도 만든 모듈에는 정수 리터럴만 쓴다.
        *(f"    ({int(major)}, {stable_date!r})," for major, stable_date in schedule),
        ")",
    ]
    return "\n".join(lines) + "\n"


def load_payload(from_file: pathlib.Path | None) -> object:
    """파일을 받으면 그 파일을 읽고, 아니면 Dash에서 일정을 받는다. Dash 응답이 1 MiB를 넘으면 `ValueError`를 낸다."""
    if from_file is not None:
        text = from_file.read_text(encoding="utf-8")
    else:
        try:
            response = urllib.request.urlopen(DASH_URL, timeout=FETCH_TIMEOUT_SECONDS)
        except urllib.error.HTTPError as error:
            # HTTP 오류도 열린 응답을 쥐고 올라온다. 닫지 않으면 Python 3.14부터 가비지 수집 때 ResourceWarning이 난다.
            error.close()
            raise
        with response:
            # 상한보다 한 바이트 더 읽어 보아, 그만큼 읽히면 본문이 상한을 넘은 것이다.
            body = response.read(MAX_DASH_RESPONSE_BYTES + 1)
        if len(body) > MAX_DASH_RESPONSE_BYTES:
            raise ValueError(f"Dash 응답 본문이 상한 {MAX_DASH_RESPONSE_BYTES}바이트를 넘음")
        text = body.decode("utf-8")
    payload: object = json.loads(text)
    return payload


def main() -> int:
    """명령줄 인자를 읽어 일정 모듈을 다시 쓰고 담은 범위와 견준 두 메이저를 알린다.

    Dash에 닿지 못했거나, Dash 자료를 읽을 수 없거나, 일정이 잘못됐거나, API에 닿지 못했거나,
    그 일정의 추정이 API의 다수 메이저와 크게 다르면 쓰지 않고 실패로 끝낸다.
    """
    parser = argparse.ArgumentParser(description="Chromium Dash의 Chrome 출시 일정으로 패키지에 넣을 일정 모듈을 만든다.")
    parser.add_argument("--from-file", type=pathlib.Path, help="Dash에서 받는 대신 읽을 JSON 파일")
    options = parser.parse_args()

    try:
        schedule = extract_schedule(load_payload(options.from_file))
    # 깊게 겹친 JSON은 해석기가 `RecursionError`를 낸다.
    except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
        print(f"Dash 자료를 읽을 수 없어 다시 쓰지 않음: {error}", file=sys.stderr)
        return 1
    # 패키지는 날짜로 이분 탐색하므로, 비었거나 순서가 어긋난 일정은 쓰기 전에 막는다.
    violations = schedule_violations(schedule)
    if violations:
        print("일정이 잘못되어 다시 쓰지 않음:\n" + "\n".join(violations), file=sys.stderr)
        return 1
    today = _today()
    estimate = _chrome.ReleaseSchedule(tuple(schedule), today).current_major(today)
    try:
        live = _chrome.dominant_major(_adapters.fetch_serving_releases())
    except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
        print(f"Version History API에서 배포 중인 release를 받지 못해 다시 쓰지 않음: {error!r}", file=sys.stderr)
        return 1
    gap_violation = estimate_gap_violation(estimate, live, today)
    if gap_violation is not None:
        print(f"새 일정의 추정을 믿을 수 없어 다시 쓰지 않음: {gap_violation}", file=sys.stderr)
        return 1
    OUTPUT.write_text(render_module(schedule, generated_on=today), encoding="utf-8")
    print(f"다시 씀: {OUTPUT} ({schedule[0][0]}부터 {schedule[-1][0]}까지 {len(schedule)}개)")
    print(f"견준 값: {today}의 추정 메이저 {estimate}, API의 다수 메이저 {live}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
