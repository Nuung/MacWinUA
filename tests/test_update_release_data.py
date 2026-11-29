"""내장 출시 일정을 만드는 도구와 그 결과물을 확인한다."""

import datetime
import itertools
import json
import pathlib
import socket
import sys
import urllib.error

import pytest

from macwinua import _adapters, _release_schedule
from tests._support import DASH_FIXTURE, HANGUL, RELEASES_PATH, SERVING_FIXTURE, CannedResponse, FakeVersionHistoryApi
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
# 모양이 틀린 Dash 자료다. 최상위가 객체가 아니거나, 마일스톤 목록이 없거나, 항목의 stable 날짜가 없거나 null이다.
MALFORMED_DASH_PAYLOADS = [
    pytest.param([], id="top-level-is-a-list"),
    pytest.param({}, id="no-mstones"),
    pytest.param({"mstones": [{"mstone": 158}]}, id="no-stable-date"),
    pytest.param({"mstones": [{"mstone": 158, "stable_date": None}]}, id="null-stable-date"),
]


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


# R-041: 모양이 틀린 Dash 자료는 `KeyError`나 `TypeError`의 traceback을 냈다.
@pytest.mark.parametrize("payload", MALFORMED_DASH_PAYLOADS)
def test_extract_schedule_rejects_malformed_payload(payload: object) -> None:
    """모양이 틀린 Dash 자료에서는 `KeyError`나 `TypeError`가 아니라 도구가 잡는 `ValueError`를 한국어 사유로 낸다."""
    with pytest.raises(ValueError) as caught:
        update_release_data.extract_schedule(payload)

    assert HANGUL.search(str(caught.value)), f"모양이 틀린 까닭을 한국어로 알리지 않음: {caught.value}"


def test_generated_module_is_deterministic() -> None:
    """같은 일정과 날짜를 주면 언제 돌려도 글자까지 같은 모듈 글을 낸다."""
    schedule = [(158, datetime.date(2026, 11, 17)), (159, datetime.date(2026, 12, 8))]

    first = update_release_data.render_module(schedule, generated_on=datetime.date(2026, 11, 29))
    second = update_release_data.render_module(schedule, generated_on=datetime.date(2026, 11, 29))

    assert first == EXPECTED_MODULE, f"만든 모듈 글이 기대한 글과 다름:\n{first}"
    assert second == first, "같은 입력인데 두 번째로 만든 글이 다름"


class DisguisedMajor(int):
    """값은 정수이지만 글자로 바꾸면 다른 글이 나오는 메이저. 만든 모듈에 그 글이 끼면 정수 리터럴이 아니게 된다."""

    def __str__(self) -> str:
        return "__import__('os')"


def test_generated_module_writes_majors_as_plain_integers() -> None:
    """만든 모듈에는 메이저를 정수 리터럴로만 쓴다. 정수의 하위 타입이 글자로 다르게 바뀌어도 그 글을 옮기지 않는다."""
    schedule: list[tuple[int, datetime.date]] = [
        (DisguisedMajor(158), datetime.date(2026, 11, 17)),
        (DisguisedMajor(159), datetime.date(2026, 12, 8)),
    ]

    rendered = update_release_data.render_module(schedule, generated_on=datetime.date(2026, 11, 29))

    assert rendered == EXPECTED_MODULE, f"메이저를 정수 리터럴로 쓰지 않음:\n{rendered}"


@pytest.mark.usefixtures("fake_api")
def test_main_writes_module_from_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--from-file`을 주면 Dash에 묻지 않고 그 파일의 일정으로 출력 모듈을 다시 쓴다.

    날짜는 2026-11-29로 고정한다. 가짜 API가 내는 그날의 실제 응답은 다수 메이저가 158이고 그날의 추정도 158이다.
    """
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(update_release_data, "_today", lambda: datetime.date(2026, 11, 29))
    monkeypatch.setattr(sys, "argv", ["update_release_data.py", "--from-file", str(DASH_FIXTURE)])

    exit_code = update_release_data.main()

    assert exit_code == 0, f"종료 코드가 0이 아님: {exit_code}"
    lines = output.read_text(encoding="utf-8").splitlines()
    generated = [line for line in lines if line.startswith("GENERATED_ON")]
    assert generated == ["GENERATED_ON = datetime.date(2026, 11, 29)"], f"만든 날짜 줄이 도구를 돌린 날짜가 아님: {generated}"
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
        pytest.param([("158", "2026-11-17"), (159, "2026-12-08")], id="mstone-is-a-string"),
        # 불 값은 정수의 하위 타입이라 True 다음 2는 1씩 느는 것처럼 보인다.
        pytest.param([(True, "2026-11-17"), (2, "2026-12-08")], id="mstone-is-a-bool"),
    ],
)
def test_main_refuses_to_write_invalid_schedule(
    milestones: list[tuple[object, str]],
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


# R-041: 모양이 틀린 Dash 자료는 `KeyError`나 `TypeError`의 traceback을 냈다.
@pytest.mark.parametrize("payload", MALFORMED_DASH_PAYLOADS)
def test_main_refuses_malformed_dash_payload(
    payload: object, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Dash 자료의 모양이 틀리면 traceback 없이 1로 끝나고 출력 모듈을 건드리지 않는다.

    마일스톤 목록을 가진 객체가 아니거나 항목에 stable 날짜 글자가 없는 자료다. 읽지 못한 까닭은 stderr에 한국어로 알린다.
    """
    source = tmp_path / "schedule.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(sys, "argv", ["update_release_data.py", "--from-file", str(source)])

    exit_code = update_release_data.main()

    assert exit_code == 1, f"모양이 틀린 Dash 자료인데 종료 코드가 1이 아님: {exit_code}"
    kept = output.read_text(encoding="utf-8")
    assert kept == "# 앞서 만든 내용\n", f"모양이 틀린 Dash 자료로 출력 모듈을 다시 씀:\n{kept}"
    error = capsys.readouterr().err
    assert HANGUL.search(error) and "Dash" in error, f"읽지 못한 까닭을 stderr에 한국어로 알리지 않음: {error!r}"


# R-051: 깊게 겹친 Dash 자료는 JSON 해석기가 낸 `RecursionError`의 traceback을 냈다.
def test_main_refuses_deeply_nested_dash_payload(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Dash 자료가 깊게 겹친 JSON이면 traceback 없이 1로 끝나고 출력 모듈을 건드리지 않는다.

    `[`를 10만 번 겹친 100 KB 남짓의 자료다. 1 MiB 상한 안이라 크기가 아니라 겹친 깊이 때문에 읽지 못한다.
    JSON 해석기는 이런 자료에서 `RecursionError`를 낸다. 읽지 못한 까닭은 stderr에 한국어로 알린다.
    """
    source = tmp_path / "schedule.json"
    source.write_text("[" * 100_000, encoding="utf-8")
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(sys, "argv", ["update_release_data.py", "--from-file", str(source)])

    exit_code = update_release_data.main()

    assert exit_code == 1, f"깊게 겹친 Dash 자료인데 종료 코드가 1이 아님: {exit_code}"
    kept = output.read_text(encoding="utf-8")
    assert kept == "# 앞서 만든 내용\n", f"깊게 겹친 Dash 자료로 출력 모듈을 다시 씀:\n{kept}"
    error = capsys.readouterr().err
    assert HANGUL.search(error) and "Dash" in error, f"읽지 못한 까닭을 stderr에 한국어로 알리지 않음: {error!r}"


def test_main_fails_when_from_file_is_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--from-file`로 없는 파일을 주면 traceback 없이 실패로 끝나고 출력 모듈을 건드리지 않는다.

    읽지 못한 파일은 stderr에 한국어 사유와 함께 알린다.
    """
    missing = tmp_path / "missing-schedule.json"
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(sys, "argv", ["update_release_data.py", "--from-file", str(missing)])

    exit_code = update_release_data.main()

    assert exit_code == 1, f"없는 파일을 줬는데 종료 코드가 1이 아님: {exit_code}"
    kept = output.read_text(encoding="utf-8")
    assert kept == "# 앞서 만든 내용\n", f"일정을 읽지 못했는데 출력 모듈을 다시 씀:\n{kept}"
    error = capsys.readouterr().err
    assert HANGUL.search(error) and missing.name in error, f"읽지 못한 파일을 stderr에 한국어로 알리지 않음: {error!r}"


@pytest.mark.parametrize(
    ("live_majors", "exit_code"),
    [
        pytest.param([158], 0, id="0-ok"),
        pytest.param([157], 0, id="1-ok"),
        pytest.param([159], 0, id="1-ahead-ok"),
        pytest.param([156], 1, id="2-fail"),
        pytest.param([160], 1, id="2-ahead-fail"),
        # 배포 중인 release가 없으면 다수 메이저를 정할 수 없어 견줄 값이 없다.
        pytest.param([], 1, id="undecided-fail"),
    ],
)
def test_update_release_data_exit_code_by_estimate_gap(
    live_majors: list[int],
    exit_code: int,
    fake_api: FakeVersionHistoryApi,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """새 일정으로 어림한 오늘의 메이저가 API의 다수 메이저와 1 넘게 벌어지면 실패로 끝나고 출력 모듈을 건드리지 않는다.

    날짜는 2026-11-29로 고정한다. Dash 고정 자료에서 158의 stable 날짜가 11-17이고 159가 12-08이라, 손으로 센 추정은 158이다.
    가짜 API는 한 메이저가 모든 사용자에게 배포 중이라고 답한다. 차이는 위아래 어느 쪽이든 같게 본다.
    """
    releases = [{"version": f"{major}.0.1.1", "fraction": 1, "fractionGroup": "1", "pinnable": False} for major in live_majors]
    fake_api.responses = [CannedResponse(json.dumps({"releases": releases, "nextPageToken": ""}).encode())]
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(update_release_data, "_today", lambda: datetime.date(2026, 11, 29))
    monkeypatch.setattr(sys, "argv", ["update_release_data.py", "--from-file", str(DASH_FIXTURE)])

    actual_exit_code = update_release_data.main()

    assert len(fake_api.requests) == 1, f"API에 다수 메이저를 한 번 묻지 않음: 요청 {len(fake_api.requests)}번"
    assert actual_exit_code == exit_code, (
        f"API의 배포 중 메이저가 {live_majors}이고 추정이 158일 때 종료 코드가 다름: {actual_exit_code}"
    )
    written = output.read_text(encoding="utf-8")
    report, error = capsys.readouterr()
    if exit_code == 0:
        assert "GENERATED_ON = datetime.date(2026, 11, 29)" in written, (
            f"차이가 1 이내인데 출력 모듈을 다시 쓰지 않음:\n{written}"
        )
        assert error == "", f"차이가 1 이내인데 stderr에 출력이 있음: {error!r}"
        assert "추정 메이저 158" in report and f"API의 다수 메이저 {live_majors[0]}" in report, (
            f"견준 두 값(추정 158, API {live_majors[0]})을 알리지 않음: {report!r}"
        )
    else:
        assert written == "# 앞서 만든 내용\n", f"추정을 믿을 수 없는데 출력 모듈을 다시 씀:\n{written}"
        assert HANGUL.search(error) and "158" in error, f"멈춘 까닭과 추정값을 stderr에 한국어로 알리지 않음: {error!r}"


def test_main_refuses_dash_response_over_one_mebibyte(
    fake_api: FakeVersionHistoryApi,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Dash 응답은 1 MiB까지만 읽는다. 넘으면 실패로 끝나고 출력 모듈을 건드리지 않으며 API에도 묻지 않는다.

    Dash 주소를 가짜 API로 돌린다. 첫 응답은 받아 둔 Dash 일정 뒤에 공백을 1 MiB 붙인, 내용은 멀쩡한 본문이다.
    """
    fake_api.responses = [
        CannedResponse(DASH_FIXTURE.read_bytes() + b" " * (1024 * 1024)),
        CannedResponse(SERVING_FIXTURE.read_bytes()),
    ]
    monkeypatch.setattr(update_release_data, "DASH_URL", fake_api.base_url + RELEASES_PATH)
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(update_release_data, "_today", lambda: datetime.date(2026, 11, 29))
    monkeypatch.setattr(sys, "argv", ["update_release_data.py"])

    exit_code = update_release_data.main()

    assert exit_code == 1, f"Dash 응답이 1 MiB를 넘는데 종료 코드가 1이 아님: {exit_code}"
    kept = output.read_text(encoding="utf-8")
    assert kept == "# 앞서 만든 내용\n", f"너무 큰 Dash 응답으로 출력 모듈을 다시 씀:\n{kept}"
    assert len(fake_api.requests) == 1, f"Dash에서 멈추지 않고 API에도 물음: 요청 {len(fake_api.requests)}번"
    error = capsys.readouterr().err
    assert HANGUL.search(error) and "Dash" in error, f"멈춘 까닭을 stderr에 한국어로 알리지 않음: {error!r}"


def closed_loopback_url() -> str:
    """루프백에서 아무도 듣지 않는 포트의 주소를 돌려준다. 빈 포트를 잠깐 잡았다가 놓아서 얻는다."""
    with socket.socket() as placeholder:
        placeholder.bind(("127.0.0.1", 0))
        port = placeholder.getsockname()[1]
    return f"http://127.0.0.1:{port}"


@pytest.mark.parametrize(
    "response",
    [
        # 응답 대신 주소를 아무도 듣지 않는 포트로 돌려, 연결 자체가 거부되게 한다.
        pytest.param(None, id="connection-refused"),
        pytest.param(CannedResponse(b'{"error": {"code": 500, "status": "INTERNAL"}}', status=500), id="http-500"),
        pytest.param(CannedResponse(b"<html></html>"), id="not-json"),
    ],
)
def test_update_release_data_fails_when_api_is_unreachable(
    response: CannedResponse | None,
    fake_api: FakeVersionHistoryApi,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Version History API에 닿지 못하거나 응답을 읽을 수 없으면, traceback 없이 실패로 끝나고 출력 모듈을 건드리지 않는다.

    견줄 값을 얻지 못한 까닭은 stderr에 한국어로 알린다.
    """
    if response is None:
        monkeypatch.setattr(_adapters, "API_BASE_URL", closed_loopback_url())
    else:
        fake_api.responses = [response]
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(update_release_data, "_today", lambda: datetime.date(2026, 11, 29))
    monkeypatch.setattr(sys, "argv", ["update_release_data.py", "--from-file", str(DASH_FIXTURE)])

    exit_code = update_release_data.main()

    assert exit_code == 1, f"API에 닿지 못했는데 종료 코드가 1이 아님: {exit_code}"
    kept = output.read_text(encoding="utf-8")
    assert kept == "# 앞서 만든 내용\n", f"API 값과 견주지 못했는데 출력 모듈을 다시 씀:\n{kept}"
    error = capsys.readouterr().err
    assert HANGUL.search(error) and "API" in error, f"API에 닿지 못한 까닭을 stderr에 한국어로 알리지 않음: {error!r}"


@pytest.mark.parametrize(
    "response",
    [
        # 응답 대신 Dash 주소를 아무도 듣지 않는 포트로 돌려, 연결 자체가 거부되게 한다.
        pytest.param(None, id="connection-refused"),
        pytest.param(CannedResponse(b"<html>Internal Server Error</html>", status=500), id="http-500"),
        # chunked로 받던 본문이 마지막 조각 없이 끊긴다. `http.client.IncompleteRead`는 `OSError`가 아니다.
        pytest.param(CannedResponse(DASH_FIXTURE.read_bytes(), chunked_without_end=True), id="cut-mid-chunked-response"),
    ],
)
def test_update_release_data_fails_when_dash_is_unreachable(
    response: CannedResponse | None,
    fake_api: FakeVersionHistoryApi,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Chromium Dash에 닿지 못하면 traceback 없이 실패로 끝나고 출력 모듈을 건드리지 않으며 API에도 묻지 않는다.

    닿지 못한 까닭은 stderr에 한국어로 알린다. HTTP 오류는 Dash 주소를 가짜 API로 돌려 첫 응답을 500으로 낸다.
    """
    if response is None:
        monkeypatch.setattr(update_release_data, "DASH_URL", closed_loopback_url())
    else:
        fake_api.responses = [response, CannedResponse(SERVING_FIXTURE.read_bytes())]
        monkeypatch.setattr(update_release_data, "DASH_URL", fake_api.base_url + RELEASES_PATH)
    output = tmp_path / "_release_schedule.py"
    output.write_text("# 앞서 만든 내용\n", encoding="utf-8")
    monkeypatch.setattr(update_release_data, "OUTPUT", output)
    monkeypatch.setattr(update_release_data, "_today", lambda: datetime.date(2026, 11, 29))
    monkeypatch.setattr(sys, "argv", ["update_release_data.py"])

    exit_code = update_release_data.main()

    assert exit_code == 1, f"Dash에 닿지 못했는데 종료 코드가 1이 아님: {exit_code}"
    kept = output.read_text(encoding="utf-8")
    assert kept == "# 앞서 만든 내용\n", f"Dash 일정을 받지 못했는데 출력 모듈을 다시 씀:\n{kept}"
    dash_requests = 0 if response is None else 1
    assert len(fake_api.requests) == dash_requests, f"Dash에서 멈추지 않고 API에도 물음: 요청 {len(fake_api.requests)}번"
    error = capsys.readouterr().err
    assert HANGUL.search(error) and "Dash" in error, f"Dash에 닿지 못한 까닭을 stderr에 한국어로 알리지 않음: {error!r}"


def test_r037_load_payload_closes_dash_error_response_before_raising(
    fake_api: FakeVersionHistoryApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-037: Dash가 HTTP 오류로 답하면 일정 도구는 그 오류 응답을 닫은 뒤 오류를 올린다. Dash 주소를 가짜 API로 돌린다."""
    fake_api.responses = [CannedResponse(b"<html>Internal Server Error</html>", status=500)]
    monkeypatch.setattr(update_release_data, "DASH_URL", fake_api.base_url + RELEASES_PATH)

    with pytest.raises(urllib.error.HTTPError) as caught:
        update_release_data.load_payload(None)

    assert caught.value.closed, "Dash의 HTTP 500 오류 응답을 닫지 않고 올림"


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
