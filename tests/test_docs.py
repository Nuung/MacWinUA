"""문서가 1.0 표면과 맞는지, 예시가 네트워크와 파일 쓰기 없이 도는지, 알려야 할 사실을 적었는지 확인한다."""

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
# 절 제목은 앞의 `## `를 뺀 글이다.
CHANGELOG_1_0_HEADING = "1.0.0"
MIGRATION_HEADING = "0.5에서 1.0으로 옮기기"
HEADERS_HEADING = "헤더"
PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```$", re.MULTILINE | re.DOTALL)
TEXT_BLOCK = re.compile(r"^```text\n(.*?)^```$", re.MULTILINE | re.DOTALL)
CODE_SPAN = re.compile(r"`([^`]+)`")
# README가 가리키는 저장소의 도구 스크립트 경로다.
TOOL_PATH = re.compile(r"(?<![\w/])tools/[\w/]+\.py")
# `<메이저>`처럼 꺾쇠로 감싼 자리표시다. 이것이 든 코드는 그대로 돌릴 수 없다.
PLACEHOLDER = re.compile(r"<[^<>\s]+>")
# Chrome 메이저를 숫자로 박아 쓴 꼴이다. UA 안의 버전과 `Chrome 140` 같은 글, `version` 인자와 `"version": 140` 같은 자료,
# `sec-ch-ua`의 브랜드 버전, 위치 인자로 준 버전.
FIXED_MAJOR = re.compile(
    r'Chrome[/ ]\d+|version"?\s*[=:]\s*"?\d+|;v=\\?"\d+|(?:user_agent|get_headers)\(\s*"(?:mac|win)"\s*,\s*"?\d+'
)
# README와 SECURITY.md가 같은 꼴로 적는 0.5 계열의 지위다. 3.10 사용자가 받는 버전과, 그 계열에 수정이 더 나오지 않는다는 것.
ZERO_FIVE_STATUS = (r"Python 3\.10에서는 pip가 0\.5\.250826을 고른다", r"0\.5 계열은 보안 수정을 포함해 더 내지 않는다")
# Windows에서 `os.mkdir`의 0700이 걸리는 Python이다. 이 권한은 CVE-2024-4030을 고친 판부터 먹는다.
WINDOWS_0700_PYTHONS = (r"CVE-2024-4030", r"3\.11\.10 이상의 3\.11", r"3\.12\.4 이상")
# 공개 이름은 `macwinua.__all__`의 셋이다. `__version__`은 그 셋과 따로 적는 모듈 속성이다.
PUBLIC_NAMES = (r"공개 이름은 .{0,40}`ua`, .{0,20}`HeaderGenerator`, .{0,20}`UAError` 셋", r"모듈 속성 `__version__`")
# `__version__`을 공개 이름과 함께 늘어놓은 꼴이다.
VERSION_AMONG_PUBLIC_NAMES = ("버전 문자열 `__version__`", "`UAError`, `__version__`")
# 0.5.250826 소스(`macwinua/__init__.py`, `ua.py`, `core.py`, `constants.py`, `exceptions.py`)에서 손으로 뽑은,
# 1.0에서 없어지거나 바뀐 이름이다. 끝의 둘은 옛 캐시 디렉터리와 3.10을 함께 지원하는 프로젝트가 걸 고정이다.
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
# 3.10을 함께 지원하는 프로젝트가 걸 고정이다. README 대응표에서는 0.5 칸이 아니라 설명 칸에 있다.
VERSION_PIN = "macwinua<1"
# 메이저가 바뀌는 시험은 내장 일정 대신 저장소에 둔 Dash 고정 자료의 일정을 쓴다. 일정을 새로 받아 지난 마일스톤이 빠져도
# 같은 날에 같은 메이저가 나온다. 자료를 받아 둔 날짜는 2026-11-29다.
DASH_SCHEDULE = tuple(update_release_data.extract_schedule(json.loads(DASH_FIXTURE.read_text(encoding="utf-8"))))
DASH_FETCHED_ON = datetime.date(2026, 11, 29)
# 그 일정으로 오늘의 메이저가 158에서 159로 바뀌는 날이다. 159의 stable 날짜 2026-12-08에서 6일 뒤다.
MAJOR_CHANGE_DAY = datetime.date(2026, 12, 14)


def python_blocks(text: str) -> list[str]:
    """마크다운의 Python 코드 블록 본문을 차례로 돌려준다."""
    return PYTHON_BLOCK.findall(text)


def run_audited(program: str) -> subprocess.CompletedProcess[str]:
    """프로그램 앞에 감사 훅을 걸고 끝에 본 사건을 찍게 붙여, 새 프로세스의 표준 입력으로 돌린다.

    환경은 시험의 것을 물려준다. 홈은 시험이 돌려 둔 빈 임시 디렉터리이고 오프라인 환경 변수는 보호막이 켜 둔 그대로다.
    `-B`로 바이트코드 파일을 쓰지 않게 한다. 감사 훅이 그것을 파일 쓰기로 적기 때문이다.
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
    """프로그램이 0으로 끝났고 stderr가 비었으며 감사 훅이 본 사건이 없는지 단언한다. 사건 목록은 표준 출력 마지막 줄이다."""
    assert result.returncode == 0, f"예시가 실패로 끝남(종료 코드 {result.returncode}):\n{result.stdout}{result.stderr}"
    assert result.stderr == "", f"예시가 stderr에 출력함:\n{result.stderr}"
    events = json.loads(result.stdout.splitlines()[-1])
    assert events == [], f"예시에 네트워크나 파일 사건이 있음: {events}"


def section(text: str, heading: str) -> str:
    """마크다운에서 `## 제목` 절의 본문(다음 `## ` 앞까지)을 돌려준다. 그 아래 `###` 절도 든다. 절이 없으면 빈 문자열이다."""
    return text.partition(f"\n## {heading}\n")[2].partition("\n## ")[0]


def name_pattern(name: str) -> str:
    """이름이 앞뒤의 다른 낱말에 붙지 않은 꼴로 나오는지 찾는 정규식을 돌려준다. 점으로 시작하는 속성 이름은 앞을 보지 않는다."""
    before = r"(?<!\w)" if re.match(r"\w", name) else ""
    return rf"{before}{re.escape(name)}(?!\w)"


def migration_table(text: str) -> tuple[list[str], list[list[str]]]:
    """README 대응표의 머리줄 칸과, 구분줄 뒤 행마다의 칸을 돌려준다. 대응표가 없으면 둘 다 비어 있다."""
    lines = [line for line in section(text, MIGRATION_HEADING).splitlines() if line.startswith("|")]
    cells = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in lines]
    return (cells[0], cells[2:]) if len(cells) > 2 else ([], [])


@pytest.mark.usefixtures("isolated_home")
@pytest.mark.parametrize(
    "document",
    [
        # R-048: README 「버전」 예시는 계산한 버전을 주는 호출을 `except UAError`로 감싼다.
        pytest.param("README.md", id="README.md"),
        # R-019: 0.5의 예시는 없어진 이름과 requests, httpx를 쓰고 함수 안에서 import했다.
        pytest.param("examples/basic_usage.py", id="examples/basic_usage.py"),
    ],
)
def test_documented_code_runs_offline_without_io(document: str) -> None:
    """문서의 Python 예시를 모두 이어 새 프로세스에서 돌리면 오류 없이 끝나고 무언가를 찍는다. 예시 파일은 통째로 돌린다.

    네트워크, 파일 쓰기, 홈 아래 읽기, stderr 출력이 없어야 한다.
    `MACWINUA_OFFLINE`을 켠 채 돌리므로 예시가 직접 하는 I/O만 본다. 라이브러리의 온라인 조회와 캐시 파일은 이 시험이 보지 않는다.
    """
    text = (ROOT / document).read_text(encoding="utf-8")
    blocks = [text] if document.endswith(".py") else python_blocks(text)
    assert blocks, f"{document}에 Python 예시가 없음"

    result = run_audited("\n".join(blocks))

    assert_ran_without_io(result)
    # 마지막 줄은 감사 훅이 찍은 사건 목록이다.
    printed = [line for line in result.stdout.splitlines()[:-1] if line.strip()]
    assert printed, f"{document}의 예시가 아무것도 찍지 않음"


# R-060: 내장 일정에 158과 159가 있다고 전제해, 일정을 새로 받아 지난 마일스톤이 빠지면 실패했다.
@pytest.mark.usefixtures("isolated_home")
def test_r056_example_survives_major_change_between_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-056: 예시는 첫 호출 뒤에 오늘의 메이저가 바뀌어도 `UAError`로 멈추지 않고 끝까지 돈다.

    일정은 Dash 고정 자료의 것으로 바꿔 끼운다. 첫 호출의 날짜는 2026-12-13(오늘의 메이저 158)이고 그 뒤는 2026-12-14(159)다.
    """
    schedule = _chrome.ReleaseSchedule(DASH_SCHEDULE, DASH_FETCHED_ON)
    day_before = MAJOR_CHANGE_DAY - datetime.timedelta(days=1)
    majors = [schedule.current_major(day) for day in (day_before, MAJOR_CHANGE_DAY)]
    assert majors == [158, 159], f"Dash 고정 자료에서 {day_before}와 {MAJOR_CHANGE_DAY}의 메이저가 158과 159가 아님: {majors}"
    days = iter([day_before])
    monkeypatch.setattr(_generator, "_SCHEDULE", schedule)
    monkeypatch.setattr(_generator, "_today", lambda: next(days, MAJOR_CHANGE_DAY))

    try:
        basic_usage.main()
    except UAError as error:
        pytest.fail(f"예시가 두 호출 사이에 메이저가 바뀌자 UAError로 멈춤: {error}")


# R-060: 내장 일정에 158과 159가 있다고 전제해, 일정을 새로 받아 지난 마일스톤이 빠지면 실패했다.
@pytest.mark.usefixtures("isolated_home")
def test_r048_readme_example_survives_major_change_between_calls() -> None:
    """R-048: README 예시는 블록의 첫 호출 뒤에 오늘의 메이저가 바뀌어도 `UAError`로 멈추지 않고 끝까지 돈다.

    블록마다 앞에 일정과 시계를 바꿔 끼우는 준비 코드를 붙여 이어 돌린다. 일정은 Dash 고정 자료의 것이다.
    시계는 블록의 첫 호출에 2026-12-13(오늘의 메이저 158)을, 그 뒤에는 2026-12-14(159)를 낸다.
    시계를 한 번만 걸면 첫 블록이 앞날을 써 버려 뒤 블록은 바뀐 날만 본다. 네트워크와 파일 사건도 없어야 한다.
    """
    day_before = MAJOR_CHANGE_DAY - datetime.timedelta(days=1)
    schedule = _chrome.ReleaseSchedule(DASH_SCHEDULE, DASH_FETCHED_ON)
    majors = [schedule.current_major(day) for day in (day_before, MAJOR_CHANGE_DAY)]
    assert majors == [158, 159], f"Dash 고정 자료에서 {day_before}와 {MAJOR_CHANGE_DAY}의 메이저가 158과 159가 아님: {majors}"
    clock = (
        "import datetime\n"
        "from macwinua import _chrome, _generator\n"
        f"_generator._SCHEDULE = _chrome.ReleaseSchedule({DASH_SCHEDULE!r}, {DASH_FETCHED_ON!r})\n"
        f"_days = iter([{day_before!r}])\n"
        f"_generator._today = lambda: next(_days, {MAJOR_CHANGE_DAY!r})\n"
    )
    blocks = python_blocks(README.read_text(encoding="utf-8"))
    assert blocks, "README에 Python 예시가 없음"

    result = run_audited("\n".join(clock + block for block in blocks))

    assert_ran_without_io(result)


def test_readme_has_no_fixed_major_literal() -> None:
    """README는 Chrome 메이저를 숫자로 박아 쓰지 않는다.

    예시가 몇 주 뒤 허용 범위를 벗어나지 않게, 메이저는 계산하거나 `<메이저>`로 쓴다.
    """
    found = [match.group(0) for match in FIXED_MAJOR.finditer(README.read_text(encoding="utf-8"))]

    assert not found, f"README에 숫자로 박은 메이저가 있음: {found}"


def readme_0_5_codes(text: str) -> list[str]:
    """README 대응표의 0.5 칸 백틱 코드를 돌려준다. 3.10을 함께 지원하는 프로젝트가 걸 고정만은 설명 칸에서 찾는다."""
    header, rows = migration_table(text)
    if "0.5" not in header or "설명" not in header:
        return []
    old, note = header.index("0.5"), header.index("설명")
    codes = [code for row in rows for code in CODE_SPAN.findall(row[old])]
    return codes + [code for row in rows for code in CODE_SPAN.findall(row[note]) if code == VERSION_PIN]


def changelog_1_0_codes(text: str) -> list[str]:
    """변경 기록 1.0.0 절의 백틱 코드를 돌려준다."""
    return CODE_SPAN.findall(section(text, CHANGELOG_1_0_HEADING))


@pytest.mark.parametrize(
    ("document", "codes_in"),
    [
        pytest.param("README.md", readme_0_5_codes, id="README.md"),
        pytest.param("CHANGELOG.md", changelog_1_0_codes, id="CHANGELOG.md"),
    ],
)
def test_docs_list_every_removed_0_5_name(document: str, codes_in: Callable[[str], list[str]]) -> None:
    """README 대응표의 0.5 칸과 변경 기록의 1.0.0 절은 0.5에서 없어지거나 바뀐 이름을 모두 백틱 코드로 적는다.

    이름은 앞뒤가 다른 낱말에 붙지 않은 꼴로 찾는다. 문서마다 이름을 찾을 곳은 매개변수다.
    """
    codes = codes_in((ROOT / document).read_text(encoding="utf-8"))
    assert codes, f"{document}에서 0.5 이름을 찾을 대응표나 절이 없음"

    missing = [name for name in REMOVED_0_5_NAMES if not any(re.search(name_pattern(name), code) for code in codes)]

    assert not missing, f"{document}에 없는 0.5 이름: {missing}"


def test_readme_header_list_matches_generated_header_order() -> None:
    """README 「헤더」 절의 이름 목록은 `get_headers`가 두 플랫폼에서 내는 이름, 순서, 대소문자와 같다."""
    blocks = TEXT_BLOCK.findall(section(README.read_text(encoding="utf-8"), HEADERS_HEADING))
    assert len(blocks) == 1, f"README 「{HEADERS_HEADING}」 절에 헤더 목록 블록이 하나가 아님: {len(blocks)}개"
    documented = blocks[0].split()
    generator = HeaderGenerator(offline=True)

    generated = {"mac": list(generator.get_headers("mac")), "win": list(generator.get_headers("win"))}

    different = {platform: names for platform, names in generated.items() if names != documented}
    assert not different, f"README 헤더 목록 {documented}가 생성한 헤더와 다름: {different}"


def test_readme_tool_paths_exist() -> None:
    """README가 적은 `tools/` 아래 스크립트는 저장소에 있다."""
    paths = sorted(set(TOOL_PATH.findall(README.read_text(encoding="utf-8"))))
    assert paths, "README에 tools 아래 스크립트 경로가 없음"

    missing = [path for path in paths if not (ROOT / path).is_file()]

    assert not missing, f"README가 적은 도구가 저장소에 없음: {missing}"


@pytest.mark.usefixtures("isolated_home")
def test_readme_migration_table_1_0_column_runs_offline() -> None:
    """대응표의 1.0 칸 가운데 자리표시 없이 백틱 코드 하나로 된 칸을 차례로 돌리면 오류 없이 끝난다.

    네트워크와 파일 사건이 없어야 한다.
    """
    header, rows = migration_table(README.read_text(encoding="utf-8"))
    assert "1.0" in header, f"README 대응표에 1.0 칸이 없음: {header}"
    column = header.index("1.0")
    codes = [
        found[1]
        for row in rows
        if (found := re.fullmatch(r"`([^`]+)`", row[column])) is not None and not PLACEHOLDER.search(found[1])
    ]
    assert codes, "README 대응표의 1.0 칸에 돌릴 코드가 없음"

    result = run_audited("from macwinua import HeaderGenerator, UAError, ua\n\n" + "\n".join(codes))

    assert_ran_without_io(result)


# 행은 꼭 알려야 하는 사실(지원 정책, 개발과 릴리스 명령, 0.5 계열의 지위)과 결함 대장이 회귀 증거로 쓰는 사실만 둔다.
@pytest.mark.parametrize(
    ("document", "required", "forbidden"),
    [
        pytest.param(
            "README.md",
            (r"Python 3\.11 이상", r"2027-10 뒤 첫 릴리스에서 하한을 3\.12로 올리고, 그때 .{0,40}PEP 695"),
            (),
            id="support-policy",
        ),
        # R-036: 0.5의 README는 Poetry 설치와 개발 절차, pre-commit을 안내했다.
        pytest.param(
            "README.md",
            (r"(?m)^uv sync$", r"(?m)^uv run pytest$"),
            ("poetry install", "poetry run", "pre-commit install", "--cov"),
            id="uv-dev-commands",
        ),
        pytest.param("README.md", (r"(?m)^ *uv run python tools/update_release_data\.py$",), (), id="release-data-command"),
        # R-042: 캡처 도구는 HTTP/1.1만 받는다. HTTP/2 캡처는 대장에 적은 NetLog 추출 명령으로 받는다.
        pytest.param(
            "README.md#릴리스 절차", (r"HTTP/2 캡처는 .{0,80}「HTTP/2 캡처 명령」",), (), id="release-h2-capture-command"
        ),
        # R-043: 라이브러리는 이미 있는 캐시 디렉터리를 그대로 쓴다. 남이 먼저 만들 수 있는 공용 디렉터리를 예로 들지 않는다.
        pytest.param(
            "README.md#캐시",
            (r"이미 있는 디렉터리의 소유자와 권한을 보지 않", r"나만 쓰는 곳"),
            ('cache_dir="/tmp', 'cache_dir="/var/tmp'),
            id="cache-dir-owned-by-user",
        ),
        # R-047: uv는 Python 버전으로 해를 갈라 한 lock 안에 두 버전을 잠그고, Poetry 1.8은 0.5.250826 하나를 잠근다.
        pytest.param(
            "README.md#설치",
            (
                r"uv는 .{0,60}3\.10에는 0\.5\.250826을, 3\.11 이상에는 1\.0을 잠근다",
                r"인터프리터에 따라 API가 다른",
                r"Poetry 1\.8은 .{0,20}0\.5\.250826 하나를",
                r"`macwinua<1`로 고정",
            ),
            ("1.0을 고를 수 없어",),
            id="mixed-python-lock",
        ),
        # R-065: `Accept-Encoding`을 덮어쓰는 주어가 클라이언트로 읽혔다. 덮어쓰는 것은 그 클라이언트로 보내는 사용자다.
        pytest.param(
            "README.md#헤더",
            (r"requests와 httpx로 보낼 때는.{0,80}`Accept-Encoding`을 `gzip, deflate`로 덮어쓴다",),
            (),
            id="accept-encoding-override-by-user",
        ),
        # R-039: 0.5는 `urllib.request.urlopen`으로 물어 깔아 둔 opener를 거쳤다. 1.0은 부를 때마다 새 opener를 만든다.
        pytest.param(
            f"CHANGELOG.md#{CHANGELOG_1_0_HEADING}",
            (r"`urllib\.request\.install_opener`로 .{0,40}쓰지 않는다", r"프록시 환경 변수", r"추정으로 돌아간다"),
            (),
            id="changelog-installed-opener-not-used",
        ),
        # R-070: 0.5는 `Accept-Encoding`을 내지 않았다. 1.0이 br, zstd까지 알려 디코더 없는 requests와 httpx가
        # 압축된 바이트를 받게 된 것을 「호환 깨짐」에 적지 않았다. 「### 호환 깨짐」 아래 한 줄에서 찾는다.
        pytest.param(
            f"CHANGELOG.md#{CHANGELOG_1_0_HEADING}",
            (r"(?m)^### 호환 깨짐\n(?:(?!### ).*\n)*- .*Accept-Encoding.*requests나 httpx.*압축된 바이트를 그대로 받는다",),
            (),
            id="changelog-accept-encoding-breaking",
        ),
        # R-040: Windows에서 0700이 걸리는 Python을 3.12.4 이상으로만 적었다. 3.11.10 이상의 3.11에서도 걸린다.
        pytest.param("README.md#캐시", WINDOWS_0700_PYTHONS, (), id="windows-0700-python-README.md"),
        pytest.param(f"CHANGELOG.md#{CHANGELOG_1_0_HEADING}", WINDOWS_0700_PYTHONS, (), id="windows-0700-python-CHANGELOG.md"),
        # R-046: README와 변경 기록이 `__version__`을 공개 이름에 넣어 넷으로 적었다.
        pytest.param("README.md", PUBLIC_NAMES, VERSION_AMONG_PUBLIC_NAMES, id="public-names-README.md"),
        pytest.param(
            f"CHANGELOG.md#{CHANGELOG_1_0_HEADING}", PUBLIC_NAMES, VERSION_AMONG_PUBLIC_NAMES, id="public-names-CHANGELOG.md"
        ),
        # R-018: 0.5의 SECURITY.md는 GitHub 템플릿 그대로였고 버전 표가 실제와 달랐다.
        pytest.param(
            "SECURITY.md",
            (
                r"\| `1\.0\.x` \| 지원한다 \|",
                r"\| `< 1\.0` \| 지원하지 않는다\. 수정이 나오지 않는다\. \|",
                r"저장소의 Security 탭에서 「Report a vulnerability」",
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
    """문서가 사용자에게 알려야 할 사실을 적었고, 없어진 안내는 남기지 않았다. 사실마다 숫자와 핵심어를 정규식으로 찾는다.

    문서 이름 뒤에 `#절 제목`을 붙이면 그 `## ` 절 안에서만 찾는다.
    """
    path, _, heading = document.partition("#")
    text = (ROOT / path).read_text(encoding="utf-8")
    if heading:
        text = section(text, heading)
        assert text, f"{path}에 「## {heading}」 절이 없음"

    missing = [pattern for pattern in required if not re.search(pattern, text)]
    leftover = [phrase for phrase in forbidden if phrase in text]

    assert not missing, f"{document}에 적어야 할 사실이 없음: {missing}"
    assert not leftover, f"{document}에 남기면 안 되는 안내가 있음: {leftover}"
