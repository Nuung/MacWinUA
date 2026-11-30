"""Check the format of the defect ledger and the regression evidence of its closed rows."""

import ast
import re

import pytest

from tests._support import ROOT, load_pyproject, pyproject_value

LEDGER = ROOT / "docs" / "review-1.0.0.md"
COLUMNS = ["ID", "Severity", "Location", "Description", "Basis", "Resolution", "Found in", "Status"]
SEVERITIES = {"critical", "high", "medium", "low"}
STATUSES = {"open", "closed"}
COMMIT_HASH = re.compile(r"`[0-9a-f]{7,40}`")


def split_cells(line: str) -> list[str]:
    """Split one table line into its cells."""
    return [cell.strip() for cell in line.strip()[1:-1].split("|")]


def ledger_table() -> tuple[list[str], list[list[str]]]:
    """Return the column names and rows of the ledger's defect table."""
    assert LEDGER.is_file(), f"defect ledger is missing: {LEDGER.relative_to(ROOT)}"
    lines = LEDGER.read_text(encoding="utf-8").splitlines()
    starts = [index for index, line in enumerate(lines) if line.startswith("| ID | Severity |")]
    assert len(starts) == 1, f"expected one defect table starting with the ID and Severity columns, found {len(starts)}"
    table: list[str] = []
    for line in lines[starts[0] :]:
        if not line.startswith("|"):
            break
        table.append(line)
    # The second line is the Markdown table divider, so it is dropped.
    return split_cells(table[0]), [split_cells(line) for line in table[2:]]


def test_ledger_rows_are_well_formed() -> None:
    """The defect table uses the fixed columns, and each row has a valid ID, severity, and status."""
    columns, rows = ledger_table()

    assert columns == COLUMNS, f"defect table has different column names: {columns}"
    assert rows, "defect table has no rows"
    violations: list[str] = []
    seen: set[str] = set()
    for line_number, row in enumerate(rows, start=1):
        if len(row) != len(COLUMNS):
            violations.append(f"row {line_number}: has {len(row)} cells instead of {len(COLUMNS)}")
            continue
        cells = dict(zip(COLUMNS, row, strict=True))
        number = cells["ID"]
        if re.fullmatch(r"R-\d{3}", number) is None:
            violations.append(f"row {line_number}: ID is not R- followed by three digits: {number}")
        if number in seen:
            violations.append(f"row {line_number}: duplicate ID: {number}")
        seen.add(number)
        if cells["Severity"] not in SEVERITIES:
            violations.append(f"{number}: severity is not one of the four levels: {cells['Severity']}")
        if cells["Status"] not in STATUSES:
            violations.append(f"{number}: status is not open or closed: {cells['Status']}")
        violations.extend(f"{number}: the {name} cell is empty" for name in ("Location", "Description") if not cells[name])
        if cells["Status"] == "closed" and cells["Resolution"].startswith("Fixed:"):
            # Between "Fixed:" and "Evidence:" come commit hashes in backticks, separated by commas.
            fixed_by = cells["Resolution"].removeprefix("Fixed:").partition("Evidence:")[0].strip().removesuffix(".")
            commits = [commit.strip() for commit in fixed_by.split(",")]
            violations.extend(
                f"{number}: value after Fixed: is not a commit hash: {commit}"
                for commit in commits
                if COMMIT_HASH.fullmatch(commit) is None
            )

    assert not violations, "defect ledger format violations:\n" + "\n".join(violations)


def collected_test_labels() -> dict[str, str]:
    """Return, for each test function in `tests/test_*.py`, its name, docstring, and the comments and decorators above it.

    Functions in probe files that pytest does not collect are not tests, so they are left out. Comments inside a
    decorator count as comments directly above the function.
    """
    labels: dict[str, str] = {}
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        for node in ast.parse(source).body:
            if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
                continue
            # start is the list index of the first decorator line (or the def line). AST line numbers start at 1.
            start = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)]) - 1
            while start > 0 and lines[start - 1].lstrip().startswith("#"):
                start -= 1
            above = "\n".join(lines[start : node.lineno - 1])
            labels[node.name] = "\n".join((labels.get(node.name, ""), node.name, ast.get_docstring(node) or "", above))
    return labels


def ruff_rule_is_enabled(code: str) -> bool:
    """Return true if a ruff rule code matches `select` and does not match `ignore`."""
    lint = pyproject_value(load_pyproject(), "tool", "ruff", "lint")
    selected = any(code.startswith(prefix) for prefix in lint.get("select", []))
    ignored = any(code.startswith(prefix) for prefix in lint.get("ignore", []))
    return selected and not ignored


def evidence_violation(evidence: str, number: str, labels: dict[str, str]) -> str | None:
    """Check that one piece of regression evidence for row `number` exists, and return the reason if it does not.

    If the evidence is a test, the row ID must appear in the test's name (as in `r036`), in its docstring, or in the
    comment directly above it (as in `R-036`).
    """
    if evidence.startswith("test_"):
        # A parametrized test is looked up by the function name before the bracket.
        name = evidence.partition("[")[0]
        if name not in labels:
            return f"no test with this name in tests/test_*.py: {evidence}"
        digits = number.removeprefix("R-")
        if re.search(rf"(?:R-|_r){digits}(?!\d)", labels[name]) is None:
            return f"row ID missing from the evidence test's name, docstring, and comment directly above: {evidence}"
        return None
    rule = re.fullmatch(r"ruff ([A-Z]+\d+)", evidence)
    if rule is not None:
        return None if ruff_rule_is_enabled(rule.group(1)) else f"rule not enabled in pyproject.toml: {evidence}"
    # Anything else is a document location. A trailing line number is removed.
    path = re.sub(r":[\d,\s-]+$", "", evidence)
    return None if (ROOT / path).is_file() else f"document location not in the repository: {evidence}"


@pytest.mark.parametrize(
    ("evidence", "violation"),
    [
        pytest.param("ruff PLC0415", None, id="enabled-rule"),
        pytest.param("ruff ZZZ999", "rule not enabled in pyproject.toml: ruff ZZZ999", id="missing-rule"),
    ],
)
def test_ruff_evidence_must_name_enabled_rule(evidence: str, violation: str | None) -> None:
    """Tool rule code evidence passes for a rule enabled in pyproject.toml and is a violation for a rule that is not."""
    assert evidence_violation(evidence, "R-020", {}) == violation, f"unexpected result for evidence {evidence!r}"


# R-058: The test did not check that evidence tests carry the row ID, and it accepted functions in probe files that
# pytest does not collect as test names.
def test_closed_rows_cite_existing_regression_evidence() -> None:
    """Closed rows cite regression evidence that exists or give a reason for not fixing. Evidence tests carry the row ID."""
    _, rows = ledger_table()
    labels = collected_test_labels()

    violations: list[str] = []
    for row in rows:
        cells = dict(zip(COLUMNS, row, strict=True))
        if cells["Status"] != "closed":
            continue
        number, handling = cells["ID"], cells["Resolution"]
        if handling.startswith("Not fixed:"):
            if not handling.removeprefix("Not fixed:").strip():
                violations.append(f"{number}: the reason for not fixing is empty")
            continue
        if not handling.startswith("Fixed:"):
            violations.append(f"{number}: the resolution of a closed row starts with neither Fixed: nor Not fixed:")
            continue
        evidences = re.findall(r"`([^`]+)`", handling.partition("Evidence:")[2])
        if not evidences:
            violations.append(f"{number}: no regression evidence in backticks after Evidence:")
        reasons = [evidence_violation(evidence, number, labels) for evidence in evidences]
        violations.extend(f"{number}: {reason}" for reason in reasons if reason is not None)

    assert not violations, "regression evidence violations in closed rows:\n" + "\n".join(violations)


def test_ledger_has_no_open_items() -> None:
    """The defect table has no row whose status is open."""
    _, rows = ledger_table()

    open_numbers = [cells["ID"] for cells in (dict(zip(COLUMNS, row, strict=True)) for row in rows) if cells["Status"] == "open"]

    assert not open_numbers, "open rows remain: " + ", ".join(open_numbers)


def test_last_change_check_found_no_new_defects() -> None:
    """The last record in the "Change checks" section has 0 in its "New defects" cell. A section without records passes.

    A record is a row of the table in that section. The check looks only at whether the "New defects" cell of the last
    row is "0".
    """
    lines = LEDGER.read_text(encoding="utf-8").splitlines()
    heading = lines.index("## Change checks")
    section: list[str] = []
    for line in lines[heading + 1 :]:
        if line.startswith("## "):
            break
        section.append(line)
    table = [split_cells(line) for line in section if line.startswith("|")]
    # The first line holds the column names and the second is the Markdown table divider, so both are dropped.
    records = table[2:]
    if not records:
        return

    columns = table[0]
    last = dict(zip(columns, records[-1], strict=True))
    assert last["New defects"] == "0", f"the last change check found new defects: {last['New defects']}"
