"""문서가 1.0 표면과 맞는지, 예시가 네트워크와 파일 쓰기 없이 도는지, 알려야 할 사실을 적었는지 확인한다."""

import json
import os
import re
import subprocess
import sys

import pytest

from tests._support import ROOT

README = ROOT / "README.md"
CHANGELOG = ROOT / "CHANGELOG.md"
CHANGELOG_1_0_HEADING = "## 1.0.0"
# 1.0.0 변경 기록이 따로 알려야 하는 것이다. 새 Python 하한, 압축 헤더, 오프라인 환경 변수.
CHANGELOG_1_0_FACTS = ("Python 3.11", "Accept-Encoding", "MACWINUA_OFFLINE")
PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```$", re.MULTILINE | re.DOTALL)
MIGRATION_HEADING = "## 0.5에서 1.0으로 옮기기"
CODE_SPAN = re.compile(r"`([^`]+)`")
# `<메이저>`처럼 꺾쇠로 감싼 자리표시다. 이것이 든 코드는 그대로 돌릴 수 없다.
PLACEHOLDER = re.compile(r"<[^<>\s]+>")
# Chrome 메이저를 숫자로 박아 쓴 꼴이다. UA 안의 버전, `version` 인자, `sec-ch-ua`의 브랜드 버전, 위치 인자로 준 버전.
FIXED_MAJOR = re.compile(r'Chrome/\d+|version\s*=\s*"?\d+|;v=\\?"\d+|(?:user_agent|get_headers)\(\s*"(?:mac|win)"\s*,\s*"?\d+')
# README와 SECURITY.md가 같은 꼴로 적는 0.5 계열의 지위다. 3.10 사용자가 받는 버전과, 그 계열에 수정이 더 나오지 않는다는 것.
ZERO_FIVE_STATUS = (r"Python 3\.10에서는 pip가 0\.5\.250826을 고른다", r"0\.5 계열은 보안 수정을 포함해 더 내지 않는다")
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


def name_pattern(name: str) -> str:
    """이름이 앞뒤의 다른 낱말에 붙지 않은 꼴로 나오는지 찾는 정규식을 돌려준다. 점으로 시작하는 속성 이름은 앞을 보지 않는다."""
    before = r"(?<!\w)" if re.match(r"\w", name) else ""
    return rf"{before}{re.escape(name)}(?!\w)"


def migration_table(text: str) -> tuple[list[str], list[list[str]]]:
    """README 대응표의 머리줄 칸과, 구분줄 뒤 행마다의 칸을 돌려준다. 대응표가 없으면 둘 다 비어 있다."""
    section = text.partition(f"\n{MIGRATION_HEADING}\n")[2].partition("\n## ")[0]
    lines = [line for line in section.splitlines() if line.startswith("|")]
    cells = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in lines]
    return (cells[0], cells[2:]) if len(cells) > 2 else ([], [])


@pytest.mark.usefixtures("isolated_home")
@pytest.mark.parametrize(
    "document",
    [
        pytest.param("README.md", id="README.md"),
        # R-019: 0.5의 예시는 없어진 이름과 requests, httpx를 쓰고 함수 안에서 import했다.
        pytest.param("examples/basic_usage.py", id="examples/basic_usage.py"),
    ],
)
def test_documented_code_runs_offline_without_io(document: str) -> None:
    """문서의 Python 예시를 모두 이어 새 프로세스에서 돌리면 오류 없이 끝난다. 예시 파일은 통째로 돌린다.

    네트워크, 파일 쓰기, 홈 아래 읽기, stderr 출력이 없어야 한다.
    """
    text = (ROOT / document).read_text(encoding="utf-8")
    blocks = [text] if document.endswith(".py") else python_blocks(text)
    assert blocks, f"{document}에 Python 예시가 없음"

    result = run_audited("\n".join(blocks))

    assert_ran_without_io(result)


def test_readme_has_no_fixed_major_literal() -> None:
    """README는 Chrome 메이저를 숫자로 박아 쓰지 않는다.

    예시가 몇 주 뒤 허용 범위를 벗어나지 않게, 메이저는 계산하거나 `<메이저>`로 쓴다.
    """
    found = [match.group(0) for match in FIXED_MAJOR.finditer(README.read_text(encoding="utf-8"))]

    assert not found, f"README에 숫자로 박은 메이저가 있음: {found}"


def test_readme_migration_table_lists_every_removed_0_5_name() -> None:
    """README 대응표의 백틱 코드에 0.5에서 없어지거나 바뀐 이름이 모두 있다. 이름은 앞뒤가 다른 낱말에 붙지 않은 꼴로 찾는다."""
    _, rows = migration_table(README.read_text(encoding="utf-8"))
    assert rows, f"README에 「{MIGRATION_HEADING}」 아래 대응표가 없음"
    codes = [code for row in rows for cell in row for code in CODE_SPAN.findall(cell)]

    missing = [name for name in REMOVED_0_5_NAMES if not any(re.search(name_pattern(name), code) for code in codes)]

    assert not missing, f"README 대응표에 없는 0.5 이름: {missing}"


def test_changelog_lists_every_removed_0_5_name() -> None:
    """변경 기록의 1.0.0 절은 README 대응표와 같은 0.5 이름을 모두 백틱 코드로 적는다.

    새 Python 하한, 압축 헤더, 오프라인 환경 변수도 그 절에서 알린다.
    """
    assert CHANGELOG.is_file(), f"변경 기록이 없음: {CHANGELOG.relative_to(ROOT)}"
    section = CHANGELOG.read_text(encoding="utf-8").partition(f"\n{CHANGELOG_1_0_HEADING}\n")[2].partition("\n## ")[0]
    assert section, f"변경 기록에 「{CHANGELOG_1_0_HEADING}」 절이 없음"
    codes = CODE_SPAN.findall(section)

    missing = [name for name in REMOVED_0_5_NAMES if not any(re.search(name_pattern(name), code) for code in codes)]
    absent = [fact for fact in CHANGELOG_1_0_FACTS if fact not in section]

    assert not missing, f"변경 기록 1.0.0 절에 없는 0.5 이름: {missing}"
    assert not absent, f"변경 기록 1.0.0 절이 알리지 않는 것: {absent}"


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


@pytest.mark.parametrize(
    ("document", "required", "forbidden"),
    [
        pytest.param(
            "README.md",
            (r"Python 3\.11 이상", r"2027-10 뒤 첫 릴리스에서 하한을 3\.12로 올리고, 그때 .{0,40}PEP 695"),
            (),
            id="support-policy",
        ),
        pytest.param(
            "README.md",
            (r"CI는 uv 0\.13\.10을 쓴다", r"(?m)^uv sync$", r"(?m)^uv run pytest$"),
            ("poetry install", "poetry run", "pre-commit install", "--cov"),
            id="uv-dev-commands",
        ),
        pytest.param("README.md", (r"(?m)^ *uv run python tools/update_release_data\.py$",), (), id="release-data-command"),
        pytest.param("README.md", (r"`v\*` 태그는 rc 버전이라도 실제 PyPI에 올라간다",), (), id="v-tag-warning"),
        pytest.param(
            "README.md",
            (
                r"requests와 httpx는 .{0,80}`Accept-Encoding`을 `gzip, deflate`로 덮어쓴다",
                r"표준 라이브러리 `urllib`은 .{0,60}`Accept-Encoding`을 뺀다",
                r"br은 .{0,40}`brotli`",
                r"requests\(urllib3\)로 .{0,40}Python 3\.13 이하에서는 `urllib3\[zstd\]`",
                r"Python 3\.14 이상에서는 표준 라이브러리",
                r"httpx로 .{0,60}`zstandard`",
            ),
            (),
            id="accept-encoding",
        ),
        pytest.param(
            "README.md",
            (r"주소창에 HTTPS 주소를 넣어 연 최상위 탐색", r"평문 http 대상과 XHR, fetch 요청에는 Chrome이 다른 값을 보낸다"),
            (),
            id="https-top-level-navigation-only",
        ),
        pytest.param(
            "README.md",
            (r"TLS 지문\(JA3, JA4\)과 HTTP/2 지문을 바꿀 수 없다", r"curl_cffi 같은 클라이언트에 이 헤더를 넘긴다"),
            (),
            id="tls-and-http2-fingerprint-limit",
        ),
        pytest.param(
            "README.md",
            (r"`Session\.headers`를 통째로", r"`urllib`은 이름을 `Sec-ch-ua`처럼"),
            (),
            id="client-reorders-headers",
        ),
        pytest.param(
            "README.md",
            (r"`Priority`는 Chrome이 HTTP/2로만 보내는", r'`headers\.pop\("Priority"\)`'),
            (),
            id="priority-pop-for-http1-clients",
        ),
        pytest.param("README.md", (r"`version`을 줘도 .{0,60}첫 호출은 최대 2초",), (), id="first-call-wait"),
        pytest.param(
            "README.md",
            (r"온라인 값과 오프라인 추정은 1 차이", r"같은 `version=<메이저-2>`가"),
            (),
            id="online-offline-gap",
        ),
        pytest.param(
            "README.md",
            (
                r"`~/Library/Caches/macwinua/`",
                r"`%LOCALAPPDATA%\\macwinua\\Cache\\`",
                r"`\$XDG_CACHE_HOME/macwinua/`",
                r"`chrome-stable-major\.json`",
                r"상대 경로를 주면 현재 디렉터리를 기준으로",
            ),
            (),
            id="cache-location",
        ),
        pytest.param(
            "README.md",
            (r"10분 동안 API에 다시 묻지 않", r"`cache_ttl=timedelta\(0\)`보다 앞선다"),
            (),
            id="retry-suppression",
        ),
        pytest.param(
            "README.md", (r"`MACWINUA_OFFLINE`은 값이 `1`, `true`, `yes`, `on`일 때 켜진다",), (), id="offline-env-values"
        ),
        pytest.param(
            "README.md",
            (r"내장 일정을 만든 날부터 180일 동안은, 온라인 값이 추정과 2 이상 다르면",),
            (),
            id="distrust-window",
        ),
        pytest.param(
            "README.md",
            (r"이름은 HTTP token 글자", r"값에는 탭 말고 ASCII 제어 문자", r"빈 문자열이거나 공백뿐이면 그 헤더를 뺀다"),
            (),
            id="extra-header-rules",
        ),
        pytest.param("README.md", (r"UTC 날짜", r"한국 시각 오전 9시"), (), id="utc-date"),
        pytest.param(
            "README.md",
            (r"Python 3\.12부터는 .{0,60}`os\.fork\(\)`.{0,40}`DeprecationWarning`", r"macOS에서는 .{0,80}프록시 조회"),
            (),
            id="fork-macos",
        ),
        pytest.param("README.md", (r"시험과 CI에서는 `MACWINUA_OFFLINE=1`",), (), id="offline-env-for-tests"),
        pytest.param(
            "README.md",
            (r"`~/\.macwinua/`는 1\.0이 쓰지 않으므로 지워도 된다", r"`cache_dir`에는 파일이 아니라 디렉터리를 준다"),
            (),
            id="old-cache-dir",
        ),
        pytest.param(
            "README.md",
            (
                r"uv, Poetry 같은 lock 도구로 Python 3\.10과 3\.11 이상을 함께 지원",
                r'`python = "\^3\.10"`',
                r"0\.5\.250826에 조용히 머문다",
                r"`macwinua<1`로 고정",
            ),
            (),
            id="mixed-python-lock",
        ),
        pytest.param(
            "README.md",
            (r"1\.x 동안 공개 이름", r"헤더 값은 실제 Chrome을 따라 바뀐"),
            (),
            id="version-policy",
        ),
        pytest.param(
            "README.md",
            (r"\A# MacWinUA\n\n> [^\n]*https://github\.com/Nuung/MacWinUA/tree/v0\.5\.250826",),
            (),
            id="docs-for-0-5",
        ),
        pytest.param("README.md", (r"다음 메이저.{0,60}받지 않는다",), (), id="next-major-not-requestable"),
        pytest.param("README.md", (r"로거 이름 `macwinua`로 DEBUG 로그만",), (), id="logging-debug-only"),
        pytest.param("README.md", (r"오류 메시지는 한국어.{0,60}문구가 아니라 예외 타입",), (), id="compare-errors-by-type"),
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
    """문서가 사용자에게 알려야 할 사실을 적었고, 없어진 안내는 남기지 않았다. 사실마다 그 문장의 꼴을 정규식으로 찾는다."""
    text = (ROOT / document).read_text(encoding="utf-8")

    missing = [pattern for pattern in required if not re.search(pattern, text)]
    leftover = [phrase for phrase in forbidden if phrase in text]

    assert not missing, f"{document}에 적어야 할 사실이 없음: {missing}"
    assert not leftover, f"{document}에 남기면 안 되는 안내가 있음: {leftover}"
