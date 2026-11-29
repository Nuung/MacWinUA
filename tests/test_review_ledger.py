"""결함 대장의 형식과 닫힌 행의 회귀 증거를 확인한다."""

import re

import pytest

from tests.conftest import ROOT, load_pyproject, pyproject_value

LEDGER = ROOT / "docs" / "review-1.0.0.md"
COLUMNS = ["번호", "심각도", "위치", "설명", "근거", "처리", "발견 회차", "상태"]
SEVERITIES = {"치명", "높음", "중간", "낮음"}
STATUSES = {"열림", "닫힘"}
COMMIT_HASH = re.compile(r"`[0-9a-f]{7,40}`")


def split_cells(line: str) -> list[str]:
    """표의 한 줄을 칸으로 나눈다."""
    return [cell.strip() for cell in line.strip()[1:-1].split("|")]


def ledger_table() -> tuple[list[str], list[list[str]]]:
    """대장 결함 표의 열 이름과 행을 돌려준다."""
    assert LEDGER.is_file(), f"결함 대장이 없음: {LEDGER.relative_to(ROOT)}"
    lines = LEDGER.read_text(encoding="utf-8").splitlines()
    starts = [index for index, line in enumerate(lines) if line.startswith("| 번호 | 심각도 |")]
    assert len(starts) == 1, f"「번호」와 「심각도」 열로 시작하는 결함 표가 하나가 아님: {len(starts)}개"
    table: list[str] = []
    for line in lines[starts[0] :]:
        if not line.startswith("|"):
            break
        table.append(line)
    # 둘째 줄은 Markdown 표 구분줄이라 뺀다.
    return split_cells(table[0]), [split_cells(line) for line in table[2:]]


def test_ledger_rows_are_well_formed() -> None:
    """결함 표는 정해진 열을 쓰고, 행마다 번호와 심각도와 상태가 정해진 값이다."""
    columns, rows = ledger_table()

    assert columns == COLUMNS, f"결함 표의 열 이름이 다름: {columns}"
    assert rows, "결함 표에 행이 없음"
    violations: list[str] = []
    seen: set[str] = set()
    for line_number, row in enumerate(rows, start=1):
        if len(row) != len(COLUMNS):
            violations.append(f"{line_number}번째 행: 칸이 {len(COLUMNS)}개가 아니라 {len(row)}개임")
            continue
        cells = dict(zip(COLUMNS, row, strict=True))
        number = cells["번호"]
        if re.fullmatch(r"R-\d{3}", number) is None:
            violations.append(f"{line_number}번째 행: 번호가 R-과 숫자 세 자리 꼴이 아님: {number}")
        if number in seen:
            violations.append(f"{line_number}번째 행: 번호가 겹침: {number}")
        seen.add(number)
        if cells["심각도"] not in SEVERITIES:
            violations.append(f"{number}: 심각도가 네 단계 가운데 하나가 아님: {cells['심각도']}")
        if cells["상태"] not in STATUSES:
            violations.append(f"{number}: 상태가 「열림」이나 「닫힘」이 아님: {cells['상태']}")
        violations.extend(f"{number}: 「{name}」 칸이 비어 있음" for name in ("위치", "설명") if not cells[name])
        if cells["상태"] == "닫힘" and cells["처리"].startswith("고침:"):
            # 「고침:」과 「증거:」 사이에는 백틱으로 감싼 커밋 해시를 쉼표로 이어 적는다.
            fixed_by = cells["처리"].removeprefix("고침:").partition("증거:")[0].strip().removesuffix(".")
            commits = [commit.strip() for commit in fixed_by.split(",")]
            violations.extend(
                f"{number}: 「고침:」 값이 커밋 해시 꼴이 아님: {commit}"
                for commit in commits
                if COMMIT_HASH.fullmatch(commit) is None
            )

    assert not violations, "결함 대장 형식 위반:\n" + "\n".join(violations)


def defined_test_names() -> set[str]:
    """tests/ 아래에 정의된 시험 함수 이름을 모은다."""
    names: set[str] = set()
    for path in (ROOT / "tests").rglob("*.py"):
        names.update(re.findall(r"^def (test_\w+)\(", path.read_text(encoding="utf-8"), flags=re.MULTILINE))
    return names


def ruff_rule_is_enabled(code: str) -> bool:
    """ruff 규칙 코드가 select에 걸리고 ignore에 걸리지 않으면 참이다."""
    lint = pyproject_value(load_pyproject(), "tool", "ruff", "lint")
    selected = any(code.startswith(prefix) for prefix in lint.get("select", []))
    ignored = any(code.startswith(prefix) for prefix in lint.get("ignore", []))
    return selected and not ignored


def evidence_violation(evidence: str, test_names: set[str]) -> str | None:
    """회귀 증거 하나가 실제로 있는지 본다. 없으면 사유를 돌려준다."""
    if evidence.startswith("test_"):
        # 매개변수화 시험은 대괄호 앞의 함수 이름으로 찾는다.
        name = evidence.partition("[")[0]
        return None if name in test_names else f"tests/에 없는 시험 이름: {evidence}"
    rule = re.fullmatch(r"ruff ([A-Z]+\d+)", evidence)
    if rule is not None:
        return None if ruff_rule_is_enabled(rule.group(1)) else f"pyproject.toml에서 켜지 않은 규칙: {evidence}"
    # 그 밖은 문서 위치로 본다. 줄 번호가 붙어 있으면 뗀다.
    path = re.sub(r":[\d,\s-]+$", "", evidence)
    return None if (ROOT / path).is_file() else f"저장소에 없는 문서 위치: {evidence}"


@pytest.mark.parametrize(
    ("evidence", "violation"),
    [
        pytest.param("ruff PLC0415", None, id="enabled-rule"),
        pytest.param("ruff ZZZ999", "pyproject.toml에서 켜지 않은 규칙: ruff ZZZ999", id="missing-rule"),
    ],
)
def test_ruff_evidence_must_name_enabled_rule(evidence: str, violation: str | None) -> None:
    """도구 규칙 코드 증거는 pyproject.toml에서 켠 규칙이면 통과하고, 켜지 않은 규칙이면 위반이다."""
    assert evidence_violation(evidence, set()) == violation, f"증거 「{evidence}」의 판정이 기대와 다름"


def test_closed_rows_cite_existing_regression_evidence() -> None:
    """닫힌 행은 실제로 있는 회귀 증거를 대거나 고치지 않는 이유를 적는다."""
    _, rows = ledger_table()
    test_names = defined_test_names()

    violations: list[str] = []
    for row in rows:
        cells = dict(zip(COLUMNS, row, strict=True))
        if cells["상태"] != "닫힘":
            continue
        number, handling = cells["번호"], cells["처리"]
        if handling.startswith("안 고침:"):
            if not handling.removeprefix("안 고침:").strip():
                violations.append(f"{number}: 고치지 않는 이유가 비어 있음")
            continue
        if not handling.startswith("고침:"):
            violations.append(f"{number}: 닫힌 행의 처리가 「고침:」이나 「안 고침:」으로 시작하지 않음")
            continue
        evidences = re.findall(r"`([^`]+)`", handling.partition("증거:")[2])
        if not evidences:
            violations.append(f"{number}: 「증거:」 뒤에 백틱으로 감싼 회귀 증거가 없음")
        reasons = [evidence_violation(evidence, test_names) for evidence in evidences]
        violations.extend(f"{number}: {reason}" for reason in reasons if reason is not None)

    assert not violations, "닫힌 행의 회귀 증거 위반:\n" + "\n".join(violations)
