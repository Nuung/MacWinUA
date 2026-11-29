"""배포물 검사 도구가 wheel과 sdist의 파일 목록과 실행 의존을 확인하는지 본다."""

import dataclasses
import io
import pathlib
import sys
import tarfile
import zipfile
from collections.abc import Callable

import pytest

from tests._support import HANGUL, ROOT, load_pyproject, pyproject_value
from tools import check_dist

VERSION = pyproject_value(load_pyproject(), "project", "version")
DIST_INFO = f"macwinua-{VERSION}.dist-info"
SDIST_TOP = f"macwinua-{VERSION}"
# 패키지에 드는 파일이다. 시험과 도구는 배포물에 넣지 않는다.
PACKAGE_FILES = (
    "macwinua/__init__.py",
    "macwinua/_adapters.py",
    "macwinua/_chrome.py",
    "macwinua/_generator.py",
    "macwinua/_release_schedule.py",
    "macwinua/py.typed",
)
METADATA = f"Metadata-Version: 2.4\nName: macwinua\nVersion: {VERSION}\nRequires-Python: >=3.11\n"


@dataclasses.dataclass
class Dist:
    """시험이 만드는 배포물. 압축 파일 이름은 따로 더 둘 수 있고, wheel과 sdist는 안에 둘 파일 이름과 내용이다."""

    wheel: dict[str, str]
    sdist: dict[str, str]
    other_archives: list[str] = dataclasses.field(default_factory=list)


def expected_dist() -> Dist:
    """wheel 파일 10개와 sdist 파일 11개를 기대 목록 그대로 담은 배포물을 돌려준다(PEP 427, PEP 639, uv_build 문서)."""
    wheel = {name: "" for name in PACKAGE_FILES}
    wheel.update(
        {
            f"{DIST_INFO}/METADATA": METADATA,
            f"{DIST_INFO}/WHEEL": "Wheel-Version: 1.0\n",
            f"{DIST_INFO}/RECORD": "",
            f"{DIST_INFO}/licenses/LICENSE.md": "MIT\n",
        }
    )
    sdist = {f"{SDIST_TOP}/{name}": "" for name in PACKAGE_FILES}
    sdist.update(
        {
            f"{SDIST_TOP}/PKG-INFO": METADATA,
            f"{SDIST_TOP}/pyproject.toml": "",
            # uv_build는 sdist에 다시 쓴 pyproject.toml을 넣으면서 다시 쓰기 전의 원본을 이 이름으로 함께 넣는다.
            # --no-sources와는 상관없다.
            f"{SDIST_TOP}/pyproject.toml.orig": "",
            f"{SDIST_TOP}/README.md": "",
            f"{SDIST_TOP}/LICENSE.md": "MIT\n",
        }
    )
    return Dist(wheel, sdist)


def directory_entry(name: str) -> tarfile.TarInfo:
    """tar 안의 디렉터리 항목을 만든다."""
    entry = tarfile.TarInfo(name)
    entry.type = tarfile.DIRTYPE
    return entry


def write_dist(directory: pathlib.Path, dist: Dist) -> None:
    """배포물을 디렉터리에 쓴다. 실제 빌드처럼 압축 파일 안에 디렉터리 항목도 넣고, 디렉터리에는 `.gitignore`도 둔다."""
    directory.mkdir()
    (directory / ".gitignore").write_text("*", encoding="utf-8")
    with zipfile.ZipFile(directory / f"macwinua-{VERSION}-py3-none-any.whl", "w") as wheel:
        for folder in ("macwinua/", f"{DIST_INFO}/", f"{DIST_INFO}/licenses/"):
            wheel.writestr(folder, "")
        for name, text in dist.wheel.items():
            wheel.writestr(name, text)
    with tarfile.open(directory / f"macwinua-{VERSION}.tar.gz", "w:gz") as sdist:
        for folder in (SDIST_TOP, f"{SDIST_TOP}/macwinua"):
            sdist.addfile(directory_entry(folder))
        for name, text in dist.sdist.items():
            data = text.encode("utf-8")
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            sdist.addfile(entry, io.BytesIO(data))
    for name in dist.other_archives:
        (directory / name).write_bytes(b"")


def add_wheel_module(dist: Dist) -> str:
    """wheel에 기대 목록에 없는 0.5 모듈을 더한다."""
    dist.wheel["macwinua/core.py"] = ""
    return "macwinua/core.py"


def drop_wheel_marker(dist: Dist) -> str:
    """wheel에서 타입 표시 파일을 뺀다."""
    del dist.wheel["macwinua/py.typed"]
    return "macwinua/py.typed"


def add_sdist_tests(dist: Dist) -> str:
    """sdist에 시험 파일을 더한다."""
    dist.sdist[f"{SDIST_TOP}/tests/conftest.py"] = ""
    return f"{SDIST_TOP}/tests/conftest.py"


def drop_sdist_readme(dist: Dist) -> str:
    """sdist에서 README를 뺀다."""
    del dist.sdist[f"{SDIST_TOP}/README.md"]
    return f"{SDIST_TOP}/README.md"


def require_in_wheel(dist: Dist) -> str:
    """wheel METADATA에 실행 의존을 더한다."""
    dist.wheel[f"{DIST_INFO}/METADATA"] += "Requires-Dist: requests>=2\n"
    return "requests>=2"


def require_in_sdist(dist: Dist) -> str:
    """sdist PKG-INFO에 실행 의존을 더한다."""
    dist.sdist[f"{SDIST_TOP}/PKG-INFO"] += "Requires-Dist: requests>=2\n"
    return "requests>=2"


def leave_old_wheel(dist: Dist) -> str:
    """배포물 디렉터리에 앞서 만든 다른 버전의 wheel을 남겨 둔다."""
    dist.other_archives.append("macwinua-0.5.250826-py3-none-any.whl")
    return "macwinua-0.5.250826-py3-none-any.whl"


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(add_wheel_module, id="wheel-extra-file"),
        pytest.param(drop_wheel_marker, id="wheel-missing-file"),
        pytest.param(add_sdist_tests, id="sdist-extra-file"),
        pytest.param(drop_sdist_readme, id="sdist-missing-file"),
        pytest.param(require_in_wheel, id="wheel-requires-dist"),
        pytest.param(require_in_sdist, id="sdist-requires-dist"),
        pytest.param(leave_old_wheel, id="extra-archive"),
    ],
)
def test_check_dist_fails_on_extra_or_missing_files_or_requires_dist(
    change: Callable[[Dist], str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """기대 목록에서 한 군데만 바꿔 파일이 하나 더 있거나, 빠졌거나, 실행 의존이 있거나, 다른 배포물이 섞이면 실패한다.

    실패한 까닭은 stderr에 한국어로 알린다. 바꾸기 전 배포물을 받는 것은 아래 양성 시험이 본다.
    """
    changed = expected_dist()
    culprit = change(changed)
    write_dist(tmp_path / "dist", changed)
    monkeypatch.setattr(sys, "argv", ["check_dist.py", str(tmp_path / "dist")])

    exit_code = check_dist.main()

    error = capsys.readouterr().err
    assert exit_code == 1, f"바꾼 배포물인데 종료 코드가 1이 아님: {exit_code}"
    assert HANGUL.search(error) and culprit in error, f"실패한 까닭({culprit})을 stderr에 한국어로 알리지 않음: {error!r}"


def test_check_dist_accepts_expected_dist_and_lists_its_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """배포물 검사 도구는 기대 목록과 같은 wheel과 sdist를 받고, 압축 파일마다 든 파일을 모두 찍는다."""
    write_dist(tmp_path / "dist", expected_dist())
    monkeypatch.setattr(sys, "argv", ["check_dist.py", str(tmp_path / "dist")])

    exit_code = check_dist.main()

    listing = capsys.readouterr().out
    assert exit_code == 0, f"기대 목록 그대로인 배포물을 받지 않음(종료 코드 {exit_code})"
    unlisted = [name for name in [*expected_dist().wheel, *expected_dist().sdist] if name not in listing]
    assert not unlisted, f"받은 배포물의 파일 목록을 다 찍지 않음: {unlisted}\n{listing}"


def test_check_dist_package_files_match_package_directory() -> None:
    """배포물 검사 도구가 기대하는 패키지 파일은 저장소 `macwinua/`에 실제로 있는 파일과 같다. 바이트코드 캐시는 뺀다."""
    actual = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "macwinua").rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }

    assert set(check_dist.PACKAGE_FILES) == actual, (
        f"배포물 검사 도구의 패키지 파일 목록이 실제와 다름. 목록에만 있음: {sorted(set(check_dist.PACKAGE_FILES) - actual)}, "
        f"디렉터리에만 있음: {sorted(actual - set(check_dist.PACKAGE_FILES))}"
    )
