"""Check the docs against the 1.0 surface, run their examples without network or file writes, and look for required facts."""

import datetime
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable

import pytest

from examples import basic_usage
from macwinua import HeaderGenerator, UAError, _chrome, _generator
from tests._support import DASH_FIXTURE, ROOT
from tools import update_release_data

README = ROOT / "README.md"
# A section heading is the text after the leading `## `.
CHANGELOG_1_0_HEADING = "1.0.0"
MIGRATION_HEADING = "Migrating from 0.5 to 1.0"
HEADERS_HEADING = "Headers"
PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```$", re.MULTILINE | re.DOTALL)
TEXT_BLOCK = re.compile(r"^```text\n(.*?)^```$", re.MULTILINE | re.DOTALL)
CODE_SPAN = re.compile(r"`([^`]+)`")
# Paths of the repository's tool scripts that the README names.
TOOL_PATH = re.compile(r"(?<![\w/])tools/[\w/]+\.py")
# A placeholder in angle brackets, such as `<major>`. Code that contains one cannot run as is.
PLACEHOLDER = re.compile(r"<[^<>\s]+>")
# Forms that hard-code a Chrome major as a number: the version in a UA and prose such as `Chrome 140`, a `version` argument and
# data such as `"version": 140`, a brand version in `sec-ch-ua`, and a version passed as a positional argument.
FIXED_MAJOR = re.compile(
    r'Chrome[/ ]\d+|version"?\s*[=:]\s*"?\d+|;v=\\?"\d+|(?:user_agent|get_headers)\(\s*"(?:mac|win)"\s*,\s*"?\d+'
)
# The status of the 0.5 series, which the README and SECURITY.md state in the same words: the version that 3.10 users get, and
# that the series gets no more fixes.
ZERO_FIVE_STATUS = (
    r"On Python 3\.10, pip picks 0\.5\.250826",
    r"The 0\.5 series gets no more releases, including security fixes",
)
# Python versions on which the 0700 mode of `os.mkdir` takes effect on Windows. The mode works from the releases that fixed
# CVE-2024-4030.
WINDOWS_0700_PYTHONS = (r"CVE-2024-4030", r"3\.11\.10 or later in the 3\.11 series", r"3\.12\.4 or later")
# The public names are the three in `macwinua.__all__`, and the sentence ends after the third. `__version__` is a module
# attribute stated apart from those three.
PUBLIC_NAMES = (
    r"three public names: .{0,40}`ua`, .{0,20}`HeaderGenerator`, .{0,20}`UAError`\.",
    r"module attribute `__version__`",
)
# Forms that list `__version__` together with the public names.
VERSION_AMONG_PUBLIC_NAMES = ("version string `__version__`", "`UAError`, `__version__`")
# Names removed or changed in 1.0, picked by hand from the 0.5.250826 source (`macwinua/__init__.py`, `ua.py`, `core.py`,
# `constants.py`, `exceptions.py`). The last two are the old cache directory and the pin for projects that also support 3.10.
REMOVED_0_5_NAMES = (
    "MacWinUA",
    "get_chrome_headers",
    "force_update",
    ".chrome",
    ".random",
    ".mac",
    ".windows",
    ".latest",
    "chrome_version",
    "data_manager",
    "DataManager",
    "APIFetchError",
    "CacheError",
    "DataValidationError",
    "macwinua.ua",
    "macwinua.core",
    "macwinua.constants",
    "macwinua.exceptions",
    "~/.macwinua",
    "macwinua<1",
)
# The pin for projects that also support 3.10. In the README migration table it is in the notes column, not the 0.5 column.
VERSION_PIN = "macwinua<1"
# Tests where the major changes use the schedule from the repository's Dash fixture instead of the built-in release schedule.
# Even after a fresh schedule drops past milestones, the same day gives the same major. The fixture was fetched on 2026-11-29.
DASH_SCHEDULE = tuple(update_release_data.extract_schedule(json.loads(DASH_FIXTURE.read_text(encoding="utf-8"))))
DASH_FETCHED_ON = datetime.date(2026, 11, 29)
# The day today's major changes from 158 to 159 under that schedule: 6 days after the 159 stable date, 2026-12-08.
MAJOR_CHANGE_DAY = datetime.date(2026, 12, 14)


def python_blocks(text: str) -> list[str]:
    """Return the bodies of the Python code blocks in the Markdown, in order."""
    return PYTHON_BLOCK.findall(text)


def run_audited(program: str) -> subprocess.CompletedProcess[str]:
    """Run the program through standard input of a new process, with an audit hook before it and an event report after it.

    The process inherits the test's environment. The home directory is the empty temporary directory the test set up, and the
    offline environment variable stays as the network guard set it.
    `-B` keeps Python from writing bytecode files, because the audit hook would record them as file writes.
    """
    return subprocess.run(
        [sys.executable, "-B", "-"],
        input=f"import tests._io_audit as _io_audit\n\n{program}\n_io_audit.report()\n",
        cwd=ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=60,
    )


def assert_ran_without_io(result: subprocess.CompletedProcess[str]) -> None:
    """Assert that the program exited with 0, wrote nothing to stderr, and the audit hook saw no events.

    The event list is the last line of standard output.
    """
    assert result.returncode == 0, f"the example failed (exit code {result.returncode}):\n{result.stdout}{result.stderr}"
    assert result.stderr == "", f"the example wrote to stderr:\n{result.stderr}"
    events = json.loads(result.stdout.splitlines()[-1])
    assert events == [], f"the example had network or file events: {events}"


def section(text: str, heading: str) -> str:
    """Return the body of the `## heading` section in the Markdown, up to the next `## `, including its `###` subsections.

    The result is an empty string if the section is missing.
    """
    return text.partition(f"\n## {heading}\n")[2].partition("\n## ")[0]


def name_pattern(name: str) -> str:
    """Return a regex that finds the name where it is not attached to other words.

    A name that starts with a dot, such as an attribute name, skips the check on its left side.
    """
    before = r"(?<!\w)" if re.match(r"\w", name) else ""
    return rf"{before}{re.escape(name)}(?!\w)"


def migration_table(text: str) -> tuple[list[str], list[list[str]]]:
    """Return the header cells of the README migration table and the cells of each row after the divider line.

    Both are empty if there is no table.
    """
    lines = [line for line in section(text, MIGRATION_HEADING).splitlines() if line.startswith("|")]
    cells = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in lines]
    return (cells[0], cells[2:]) if len(cells) > 2 else ([], [])


@pytest.mark.usefixtures("isolated_home")
@pytest.mark.parametrize(
    "document",
    [
        # R-048: The README "Versions" example wraps the call that passes a computed version in `except UAError`.
        pytest.param("README.md", id="README.md"),
        # R-019: The 0.5 example used removed names and requests and httpx, and imported inside a function.
        pytest.param("examples/basic_usage.py", id="examples/basic_usage.py"),
    ],
)
def test_documented_code_runs_offline_without_io(document: str) -> None:
    """The document's Python examples, joined and run in a new process, finish without errors and print something.

    An example file runs as a whole. There must be no network access, file writes, reads under the home directory, or output to
    stderr. The test runs with `MACWINUA_OFFLINE` on, so it sees only the I/O the examples do themselves. It does not cover the
    library's online fetch or cache file.
    """
    text = (ROOT / document).read_text(encoding="utf-8")
    blocks = [text] if document.endswith(".py") else python_blocks(text)
    assert blocks, f"{document} has no Python example"

    result = run_audited("\n".join(blocks))

    assert_ran_without_io(result)
    # The last line is the event list that the audit hook printed.
    printed = [line for line in result.stdout.splitlines()[:-1] if line.strip()]
    assert printed, f"the examples in {document} printed nothing"


# R-060: The test assumed that the built-in release schedule has 158 and 159, so it failed once a fresh schedule dropped past
# milestones.
@pytest.mark.usefixtures("isolated_home")
def test_r056_example_survives_major_change_between_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-056: The example runs to the end without stopping on `UAError` when today's major changes after the first call.

    The schedule is swapped for the one in the Dash fixture. The first call sees 2026-12-13 (today's major 158), and later calls
    see 2026-12-14 (159).
    """
    schedule = _chrome.ReleaseSchedule(DASH_SCHEDULE, DASH_FETCHED_ON)
    day_before = MAJOR_CHANGE_DAY - datetime.timedelta(days=1)
    majors = [schedule.current_major(day) for day in (day_before, MAJOR_CHANGE_DAY)]
    assert majors == [158, 159], (
        f"the majors on {day_before} and {MAJOR_CHANGE_DAY} in the Dash fixture are not 158 and 159: {majors}"
    )
    days = iter([day_before])
    monkeypatch.setattr(_generator, "_SCHEDULE", schedule)
    monkeypatch.setattr(_generator, "_today", lambda: next(days, MAJOR_CHANGE_DAY))

    try:
        basic_usage.main()
    except UAError as error:
        pytest.fail(f"the example stopped on UAError when the major changed between two calls: {error}")


# R-060: The test assumed that the built-in release schedule has 158 and 159, so it failed once a fresh schedule dropped past
# milestones.
@pytest.mark.usefixtures("isolated_home")
def test_r048_readme_example_survives_major_change_between_calls() -> None:
    """R-048: The README examples run to the end without stopping on `UAError` when the major changes after a block's first call.

    Each block gets setup code in front that swaps in the schedule and the clock, and the blocks run together. The schedule is the
    one in the Dash fixture. The clock returns 2026-12-13 (today's major 158) for a block's first call and 2026-12-14 (159) after
    that. If the clock were set only once, the first block would use up the earlier day and later blocks would see only the
    changed day. There must be no network or file events either.
    """
    day_before = MAJOR_CHANGE_DAY - datetime.timedelta(days=1)
    schedule = _chrome.ReleaseSchedule(DASH_SCHEDULE, DASH_FETCHED_ON)
    majors = [schedule.current_major(day) for day in (day_before, MAJOR_CHANGE_DAY)]
    assert majors == [158, 159], (
        f"the majors on {day_before} and {MAJOR_CHANGE_DAY} in the Dash fixture are not 158 and 159: {majors}"
    )
    clock = (
        "import datetime\n"
        "from macwinua import _chrome, _generator\n"
        f"_generator._SCHEDULE = _chrome.ReleaseSchedule({DASH_SCHEDULE!r}, {DASH_FETCHED_ON!r})\n"
        f"_days = iter([{day_before!r}])\n"
        f"_generator._today = lambda: next(_days, {MAJOR_CHANGE_DAY!r})\n"
    )
    blocks = python_blocks(README.read_text(encoding="utf-8"))
    assert blocks, "the README has no Python example"

    result = run_audited("\n".join(clock + block for block in blocks))

    assert_ran_without_io(result)


def test_readme_has_no_fixed_major_literal() -> None:
    """The README does not hard-code a Chrome major as a number.

    A major is computed or written as `<major>`, so the examples stay within the accepted range weeks later.
    """
    found = [match.group(0) for match in FIXED_MAJOR.finditer(README.read_text(encoding="utf-8"))]

    assert not found, f"the README hard-codes a major as a number: {found}"


def readme_0_5_codes(text: str) -> list[str]:
    """Return the backtick code in the 0.5 column of the README migration table.

    Only the pin for projects that also support 3.10 is taken from the notes column.
    """
    header, rows = migration_table(text)
    if "0.5" not in header or "Notes" not in header:
        return []
    old, note = header.index("0.5"), header.index("Notes")
    codes = [code for row in rows for code in CODE_SPAN.findall(row[old])]
    return codes + [code for row in rows for code in CODE_SPAN.findall(row[note]) if code == VERSION_PIN]


def changelog_1_0_codes(text: str) -> list[str]:
    """Return the backtick code in the 1.0.0 section of the changelog."""
    return CODE_SPAN.findall(section(text, CHANGELOG_1_0_HEADING))


@pytest.mark.parametrize(
    ("document", "codes_in"),
    [
        pytest.param("README.md", readme_0_5_codes, id="README.md"),
        pytest.param("CHANGELOG.md", changelog_1_0_codes, id="CHANGELOG.md"),
    ],
)
def test_docs_list_every_removed_0_5_name(document: str, codes_in: Callable[[str], list[str]]) -> None:
    """The README table's 0.5 column and the changelog's 1.0.0 section list every name removed or changed since 0.5 as code.

    A name counts only where it is not attached to other words. Where to look in each document is a parameter.
    """
    codes = codes_in((ROOT / document).read_text(encoding="utf-8"))
    assert codes, f"{document} has no table or section to look for 0.5 names in"

    missing = [name for name in REMOVED_0_5_NAMES if not any(re.search(name_pattern(name), code) for code in codes)]

    assert not missing, f"0.5 names missing from {document}: {missing}"


def test_readme_header_list_matches_generated_header_order() -> None:
    """The name list in the README "Headers" section has the names, order, and casing `get_headers` gives on both platforms."""
    blocks = TEXT_BLOCK.findall(section(README.read_text(encoding="utf-8"), HEADERS_HEADING))
    assert len(blocks) == 1, f'the README "{HEADERS_HEADING}" section does not have exactly one header list block: {len(blocks)}'
    documented = blocks[0].split()
    generator = HeaderGenerator(offline=True)

    generated = {"mac": list(generator.get_headers("mac")), "win": list(generator.get_headers("win"))}

    different = {platform: names for platform, names in generated.items() if names != documented}
    assert not different, f"the README header list {documented} differs from the generated headers: {different}"


def test_readme_tool_paths_exist() -> None:
    """The scripts under `tools/` that the README names exist in the repository."""
    paths = sorted(set(TOOL_PATH.findall(README.read_text(encoding="utf-8"))))
    assert paths, "the README names no script under tools"

    missing = [path for path in paths if not (ROOT / path).is_file()]

    assert not missing, f"tools named in the README are missing from the repository: {missing}"


@pytest.mark.usefixtures("isolated_home")
def test_readme_migration_table_1_0_column_runs_offline() -> None:
    """The 1.0 column cells that are a single backtick code without placeholders, run in order, finish without errors.

    There must be no network or file events.
    """
    header, rows = migration_table(README.read_text(encoding="utf-8"))
    assert "1.0" in header, f"the README migration table has no 1.0 column: {header}"
    column = header.index("1.0")
    codes = [
        found[1]
        for row in rows
        if (found := re.fullmatch(r"`([^`]+)`", row[column])) is not None and not PLACEHOLDER.search(found[1])
    ]
    assert codes, "the README migration table has no code to run in the 1.0 column"

    result = run_audited("from macwinua import HeaderGenerator, UAError, ua\n\n" + "\n".join(codes))

    assert_ran_without_io(result)


# The rows cover only facts users must be told (support policy, development and release commands, the status of the 0.5
# series) and facts the defect ledger uses as regression evidence.
@pytest.mark.parametrize(
    ("document", "required", "forbidden"),
    [
        pytest.param(
            "README.md",
            (r"Python 3\.11 or later", r"\(2027-10\) raises the minimum to 3\.12 and .{0,40}PEP 695"),
            (),
            id="support-policy",
        ),
        # R-036: The 0.5 README described installing and developing with Poetry, and pre-commit.
        pytest.param(
            "README.md",
            (r"(?m)^uv sync$", r"(?m)^uv run pytest$"),
            ("poetry install", "poetry run", "pre-commit install", "--cov"),
            id="uv-dev-commands",
        ),
        pytest.param("README.md", (r"(?m)^ *uv run python tools/update_release_data\.py$",), (), id="release-data-command"),
        # R-042: The capture tool records HTTP/1.1 only. The HTTP/2 capture comes from the ledger's NetLog extraction command.
        pytest.param(
            "README.md#Release process", (r'HTTP/2 capture .{0,80}"HTTP/2 capture command"',), (), id="release-h2-capture-command"
        ),
        # R-043: The library uses an existing cache directory as is. The docs must not suggest a shared directory that others can
        # create first.
        pytest.param(
            "README.md#Cache",
            (r"does not check the owner or permissions of an existing directory", r"only you can write to"),
            ('cache_dir="/tmp', 'cache_dir="/var/tmp'),
            id="cache-dir-owned-by-user",
        ),
        # R-047: uv splits the resolution by Python version and locks two versions in one lock file, and Poetry 1.8 locks only
        # 0.5.250826.
        pytest.param(
            "README.md#Installation",
            (
                r"uv .{0,80}locks 0\.5\.250826 for Python 3\.10 and 1\.0 for 3\.11 and later",
                r"different API depending on the interpreter",
                r"Poetry 1\.8 locks only 0\.5\.250826",
                r"pin `macwinua<1`",
            ),
            ("cannot pick 1.0",),
            id="mixed-python-lock",
        ),
        # R-065: The sentence read as if the client itself overwrote `Accept-Encoding`. The user who sends with that client
        # overwrites it.
        pytest.param(
            "README.md#Headers",
            (r"When you send .{0,40}requests or httpx.{0,80}overwrite `Accept-Encoding` with `gzip, deflate`",),
            (),
            id="accept-encoding-override-by-user",
        ),
        # R-039: 0.5 asked with `urllib.request.urlopen`, which went through the installed opener. 1.0 builds a new opener on
        # every call.
        pytest.param(
            f"CHANGELOG.md#{CHANGELOG_1_0_HEADING}",
            (
                r"does not use an opener installed with `urllib\.request\.install_opener`",
                r"proxy environment variables",
                r"falls back to the schedule estimate",
            ),
            (),
            id="changelog-installed-opener-not-used",
        ),
        # R-070: 0.5 did not send `Accept-Encoding`. "Breaking changes" did not say that 1.0 now advertises br and zstd, so
        # requests and httpx without decoders receive compressed bytes. The pattern looks for one line under
        # "### Breaking changes".
        pytest.param(
            f"CHANGELOG.md#{CHANGELOG_1_0_HEADING}",
            (r"(?m)^### Breaking changes\n(?:(?!### ).*\n)*- .*Accept-Encoding.*requests or httpx.*compressed bytes unchanged",),
            (),
            id="changelog-accept-encoding-breaking",
        ),
        # R-040: The docs said the 0700 mode on Windows applies only on 3.12.4 or later. It also applies on 3.11.10 or later in
        # the 3.11 series.
        pytest.param("README.md#Cache", WINDOWS_0700_PYTHONS, (), id="windows-0700-python-README.md"),
        pytest.param(f"CHANGELOG.md#{CHANGELOG_1_0_HEADING}", WINDOWS_0700_PYTHONS, (), id="windows-0700-python-CHANGELOG.md"),
        # R-046: The README and the changelog put `__version__` among the public names, listing four.
        pytest.param("README.md", PUBLIC_NAMES, VERSION_AMONG_PUBLIC_NAMES, id="public-names-README.md"),
        pytest.param(
            f"CHANGELOG.md#{CHANGELOG_1_0_HEADING}", PUBLIC_NAMES, VERSION_AMONG_PUBLIC_NAMES, id="public-names-CHANGELOG.md"
        ),
        # R-018: The 0.5 SECURITY.md was the GitHub template as is, and its version table did not match the real versions.
        pytest.param(
            "SECURITY.md",
            (
                r"\| `1\.0\.x` \| Supported \|",
                r"\| `< 1\.0` \| Not supported\. No fixes will be released\. \|",
                r'Security tab, click "Report a vulnerability"',
            ),
            ("Use this section", "5.1.x"),
            id="security-supported-versions-and-reporting-path",
        ),
        *(
            pytest.param(document, ZERO_FIVE_STATUS, (), id=f"readme-and-security-agree-on-0-5-status-{document}")
            for document in ("README.md", "SECURITY.md")
        ),
    ],
)
def test_docs_state_required_facts(document: str, required: tuple[str, ...], forbidden: tuple[str, ...]) -> None:
    """The document states the facts users must be told and keeps no removed instructions.

    Each fact is a regex on its numbers and words. A `#heading` after the document name limits the search to that `## ` section.
    """
    path, _, heading = document.partition("#")
    text = (ROOT / path).read_text(encoding="utf-8")
    if heading:
        text = section(text, heading)
        assert text, f'{path} has no "## {heading}" section'

    missing = [pattern for pattern in required if not re.search(pattern, text)]
    leftover = [phrase for phrase in forbidden if phrase in text]

    assert not missing, f"{document} is missing required facts: {missing}"
    assert not leftover, f"{document} still has instructions that should be gone: {leftover}"
