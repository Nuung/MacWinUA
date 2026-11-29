"""내장 출시 일정을 만드는 도구와 그 결과물을 확인한다."""

import datetime
import itertools
import json
import pathlib
import sys

import pytest

from macwinua import _release_schedule
from tests._support import DASH_FIXTURE, HANGUL
from tools import update_release_data

# 도구가 내야 하는 모듈 글을 손으로 적었다. 서식은 ruff format이 내는 꼴이다.
EXPECTED_MODULE = '''\
"""Chromium Dash에서 받은 Chrome stable 출시 일정. `tools/update_release_data.py`가 만들며 손으로 고치지 않는다."""

import datetime

GENERATED_ON = datetime.date(2026, 11, 29)
SCHEDULE: tuple[tuple[int, datetime.date], ...] = (
    (158, datetime.date(2026, 11, 17)),
    (159, datetime.date(2026, 12, 8)),
)
'''


def test_extracts_major_and_date_from_dash_fixture() -> None:
    """Dash 응답에서 메이저와 stable 날짜만 뽑는다. 기대값은 Dash 일정표에서 손으로 옮겼다."""
    payload = json.loads(DASH_FIXTURE.read_text(encoding="utf-8"))

    schedule = update_release_data.extract_schedule(payload)

    assert len(schedule) == 50, f"고정 자료의 마일스톤 50개를 모두 뽑지 않음: {len(schedule)}개"
    assert schedule[0] == (149, datetime.date(2026, 6, 2)), f"첫 항목이 149와 2026-06-02가 아님: {schedule[0]}"
    assert schedule[-1] == (198, datetime.date(2028, 7, 11)), f"끝 항목이 198과 2028-07-11이 아님: {schedule[-1]}"
    stable_dates = dict(schedule)
    # 연말에는 간격이 2주가 아니다. 159는 3주, 160은 4주 뒤다.
    assert stable_dates[158] == datetime.date(2026, 11, 17), f"158의 stable 날짜가 다름: {stable_dates[158]}"
    assert stable_dates[159] == datetime.date(2026, 12, 8), f"159의 stable 날짜가 다름: {stable_dates[159]}"
    assert stable_dates[160] == datetime.date(2027, 1, 5), f"160의 stable 날짜가 다름: {stable_dates[160]}"


def test_generated_module_is_deterministic() -> None:
    """같은 일정과 날짜를 주면 언제 돌려도 글자까지 같은 모듈 글을 낸다."""
    schedule = [(158, datetime.date(2026, 11, 17)), (159, datetime.date(2026, 12, 8))]

    first = update_release_data.render_module(schedule, generated_on=datetime.date(2026, 11, 29))
    second = update_release_data.render_module(schedule, generated_on=datetime.date(2026, 11, 29))

    assert first == EXPECTED_MODULE, f"만든 모듈 글이 기대한 글과 다름:\n{first}"
    assert second == first, "같은 입력인데 두 번째로 만든 글이 다름"


def test_main_writes_module_from_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--from-file`을 주면 Dash에 묻지 않고 그 파일의 일정으로 출력 모듈을 다시 쓴다."""
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(sys, "argv", ["update_release_data.py", "--from-file", str(DASH_FIXTURE)])
    started_on = datetime.datetime.now(datetime.UTC).date()

    exit_code = update_release_data.main()

    finished_on = datetime.datetime.now(datetime.UTC).date()
    assert exit_code == 0, f"종료 코드가 0이 아님: {exit_code}"
    lines = output.read_text(encoding="utf-8").splitlines()
    # 만든 날짜는 도구를 돌린 UTC 날짜다. 자정을 넘기며 돌아도 되게 앞뒤 날짜를 모두 받는다.
    generated = [line for line in lines if line.startswith("GENERATED_ON")]
    assert generated in ([f"GENERATED_ON = {started_on!r}"], [f"GENERATED_ON = {finished_on!r}"]), (
        f"만든 날짜 줄이 도구를 돌린 날짜가 아님: {generated}"
    )
    entries = [line for line in lines if line.startswith("    (")]
    assert len(entries) == 50, f"고정 자료의 마일스톤 50개를 모두 쓰지 않음: {len(entries)}개"
    assert entries[0] == "    (149, datetime.date(2026, 6, 2)),", f"첫 항목이 다름: {entries[0]}"
    assert entries[-1] == "    (198, datetime.date(2028, 7, 11)),", f"끝 항목이 다름: {entries[-1]}"
    report = capsys.readouterr().out
    assert "149부터 198까지 50개" in report, f"담은 범위를 알리지 않음: {report!r}"


@pytest.mark.parametrize(
    "milestones",
    [
        pytest.param([], id="empty"),
        # 메이저는 이어지지만 날짜가 거꾸로다.
        pytest.param([(158, "2026-12-08"), (159, "2026-11-17")], id="dates-not-ascending"),
        pytest.param([(158, "2026-11-17"), (159, "2026-11-17")], id="same-date"),
        # 날짜는 늘지만 159가 없다.
        pytest.param([(158, "2026-11-17"), (160, "2027-01-05")], id="missing-major"),
    ],
)
def test_main_refuses_to_write_invalid_schedule(
    milestones: list[tuple[int, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """받은 일정이 비었거나, 날짜가 늘지 않거나, 빠진 메이저가 있으면 실패로 끝나고 출력 모듈을 건드리지 않는다."""
    payload = {"mstones": [{"mstone": major, "stable_date": f"{day}T00:00:00"} for major, day in milestones]}
    source = tmp_path / "schedule.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(sys, "argv", ["update_release_data.py", "--from-file", str(source)])

    exit_code = update_release_data.main()

    assert exit_code != 0, "잘못된 일정인데 종료 코드가 0임"
    kept = output.read_text(encoding="utf-8")
    assert kept == "# 앞서 만든 내용\n", f"잘못된 일정으로 출력 모듈을 다시 씀:\n{kept}"
    error = capsys.readouterr().err
    assert HANGUL.search(error), f"쓰지 않은 까닭을 stderr에 한국어로 알리지 않음: {error!r}"


def test_embedded_schedule_is_sorted_and_contiguous() -> None:
    """패키지에 넣은 일정은 메이저가 1씩 늘고 날짜도 늘어난다. 날짜로 이분 탐색하는 쪽의 전제다."""
    schedule = _release_schedule.SCHEDULE

    assert len(schedule) >= 2, f"내장 일정의 항목이 둘보다 적음: {len(schedule)}개"
    violations = [
        f"{major}({stable_date}) 다음이 {next_major}({next_date})"
        for (major, stable_date), (next_major, next_date) in itertools.pairwise(schedule)
        if next_major != major + 1 or next_date <= stable_date
    ]
    assert not violations, "내장 일정에 빠진 메이저나 뒤바뀐 날짜가 있음:\n" + "\n".join(violations)
