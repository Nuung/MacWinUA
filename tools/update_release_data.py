"""Chromium Dash의 Chrome 출시 일정으로 패키지에 넣을 일정 모듈을 만든다.

쓰는 법:
    uv run python tools/update_release_data.py
    uv run python tools/update_release_data.py --from-file tests/data/chromiumdash-schedule-2026-11-29.json
"""

import argparse
import datetime
import json
import pathlib
import sys
import urllib.request
from typing import Any

DASH_URL = "https://chromiumdash.appspot.com/fetch_milestone_schedule?offset=-10&n=50"
OUTPUT = pathlib.Path(__file__).resolve().parent.parent / "macwinua" / "_release_schedule.py"
# Dash 응답을 기다리는 시간(초).
FETCH_TIMEOUT_SECONDS = 30.0


def extract_schedule(payload: dict[str, Any]) -> list[tuple[int, datetime.date]]:
    """Dash 응답의 마일스톤마다 메이저 번호와 stable 날짜만 뽑는다."""
    return [
        (milestone["mstone"], datetime.datetime.fromisoformat(milestone["stable_date"]).date())
        for milestone in payload["mstones"]
    ]


def render_module(schedule: list[tuple[int, datetime.date]], *, generated_on: datetime.date) -> str:
    """일정과 만든 날짜를 담은 Python 모듈 글을 돌려준다. 같은 입력이면 글자까지 같다."""
    lines = [
        '"""Chromium Dash에서 받은 Chrome stable 출시 일정. `tools/update_release_data.py`가 만들며 손으로 고치지 않는다."""',
        "",
        "import datetime",
        "",
        f"GENERATED_ON = {generated_on!r}",
        "SCHEDULE: tuple[tuple[int, datetime.date], ...] = (",
        *(f"    ({major}, {stable_date!r})," for major, stable_date in schedule),
        ")",
    ]
    return "\n".join(lines) + "\n"


def load_payload(from_file: pathlib.Path | None) -> dict[str, Any]:
    """파일을 받으면 그 파일을 읽고, 아니면 Dash에서 일정을 받는다."""
    if from_file is not None:
        text = from_file.read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(DASH_URL, timeout=FETCH_TIMEOUT_SECONDS) as response:
            text = response.read().decode("utf-8")
    payload: dict[str, Any] = json.loads(text)
    return payload


def main() -> int:
    """명령줄 인자를 읽어 일정 모듈을 다시 쓰고 담은 범위를 알린다."""
    parser = argparse.ArgumentParser(description="Chromium Dash의 Chrome 출시 일정으로 패키지에 넣을 일정 모듈을 만든다.")
    parser.add_argument("--from-file", type=pathlib.Path, help="Dash에서 받는 대신 읽을 JSON 파일")
    options = parser.parse_args()

    schedule = extract_schedule(load_payload(options.from_file))
    today = datetime.datetime.now(datetime.UTC).date()
    OUTPUT.write_text(render_module(schedule, generated_on=today), encoding="utf-8")
    print(f"다시 씀: {OUTPUT} ({schedule[0][0]}부터 {schedule[-1][0]}까지 {len(schedule)}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
