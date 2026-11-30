"""배포물 디렉터리의 wheel과 sdist에 든 파일이 기대 목록과 같고 실행 의존이 없는지 확인하고, 그 파일 목록을 찍는다.

쓰는 법(저장소 루트에서):
    uv build --no-sources
    uv run python tools/check_dist.py dist
"""

import argparse
import pathlib
import sys
import tarfile
import tomllib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
# 패키지에 드는 파일이다. 시험과 도구는 배포물에 넣지 않는다.
PACKAGE_FILES = (
    "macwinua/__init__.py",
    "macwinua/_adapters.py",
    "macwinua/_chrome.py",
    "macwinua/_generator.py",
    "macwinua/_release_schedule.py",
    "macwinua/py.typed",
)


def expected_wheel_files(version: str) -> set[str]:
    """wheel에 있어야 하는 파일이다. 메타데이터 셋(PEP 427)과 라이선스 파일(PEP 639)이 패키지 파일과 함께 든다."""
    dist_info = f"macwinua-{version}.dist-info"
    return {*PACKAGE_FILES, *(f"{dist_info}/{name}" for name in ("METADATA", "WHEEL", "RECORD", "licenses/LICENSE.md"))}


def expected_sdist_files(version: str) -> set[str]:
    """sdist에 있어야 하는 파일이다. uv_build는 `pyproject.toml`을 고쳐 넣을 때 원본을 `pyproject.toml.orig`로 함께 넣는다."""
    top_files = ("PKG-INFO", "pyproject.toml", "pyproject.toml.orig", "README.md", "LICENSE.md")
    return {f"macwinua-{version}/{name}" for name in (*top_files, *PACKAGE_FILES)}


def requirements(metadata: str) -> list[str]:
    """메타데이터 글에 적힌 실행 의존(`Requires-Dist`)을 돌려준다."""
    prefix = "Requires-Dist:"
    return [line.removeprefix(prefix).strip() for line in metadata.splitlines() if line.startswith(prefix)]


def wheel_contents(path: pathlib.Path, metadata_name: str) -> tuple[set[str], str]:
    """wheel의 파일 이름(디렉터리 항목은 뺌)과 METADATA 글을 돌려준다. METADATA가 없으면 글은 비어 있다."""
    with zipfile.ZipFile(path) as wheel:
        names = {info.filename for info in wheel.infolist() if not info.is_dir()}
        metadata = wheel.read(metadata_name).decode("utf-8") if metadata_name in names else ""
    return names, metadata


def sdist_contents(path: pathlib.Path, metadata_name: str) -> tuple[set[str], str]:
    """sdist의 파일 이름(디렉터리 항목은 뺌)과 PKG-INFO 글을 돌려준다. 압축을 풀지 않고 목록과 그 파일 하나만 읽는다."""
    with tarfile.open(path, "r:gz") as sdist:
        members = {member.name: member for member in sdist.getmembers() if not member.isdir()}
        file = sdist.extractfile(members[metadata_name]) if metadata_name in members else None
        metadata = file.read().decode("utf-8") if file is not None else ""
    return set(members), metadata


def file_violations(kind: str, found: set[str], expected: set[str]) -> list[str]:
    """찾은 파일 목록이 기대 목록과 다른 곳을 사유로 돌려준다."""
    violations = [f"missing from the {kind}: {name}" for name in sorted(expected - found)]
    violations += [f"unexpected in the {kind}: {name}" for name in sorted(found - expected)]
    return violations


def dist_violations(directory: pathlib.Path, version: str) -> tuple[list[str], list[str]]:
    """배포물 디렉터리를 검사해 (찍을 파일 목록, 위반 사유)를 돌려준다. 위반이 없으면 사유는 빈 목록이다."""
    wheel_name = f"macwinua-{version}-py3-none-any.whl"
    sdist_name = f"macwinua-{version}.tar.gz"
    # uv build가 함께 두는 `.gitignore` 같은 파일은 배포물이 아니라서 보지 않는다.
    archives = sorted(path.name for path in directory.iterdir() if path.name.endswith((".whl", ".tar.gz")))
    if archives != sorted([wheel_name, sdist_name]):
        return [], [f"the distributions are not exactly {wheel_name} and {sdist_name}: {archives}"]
    wheel_files, wheel_metadata = wheel_contents(directory / wheel_name, f"macwinua-{version}.dist-info/METADATA")
    sdist_files, sdist_metadata = sdist_contents(directory / sdist_name, f"macwinua-{version}/PKG-INFO")
    violations = file_violations("wheel", wheel_files, expected_wheel_files(version))
    violations += file_violations("sdist", sdist_files, expected_sdist_files(version))
    violations += [f"wheel METADATA has a runtime dependency: {name}" for name in requirements(wheel_metadata)]
    violations += [f"sdist PKG-INFO has a runtime dependency: {name}" for name in requirements(sdist_metadata)]
    listing = [f"{wheel_name} ({len(wheel_files)} files)", *sorted(wheel_files)]
    listing += [f"{sdist_name} ({len(sdist_files)} files)", *sorted(sdist_files)]
    return listing, violations


def main() -> int:
    """명령줄로 받은 배포물 디렉터리를 `pyproject.toml`의 버전으로 검사한다. 위반이 있으면 사유를 알리고 1로 끝난다."""
    parser = argparse.ArgumentParser(description="Check the file list and runtime dependencies of the distributions.")
    parser.add_argument("directory", type=pathlib.Path, help="directory where uv build put the distributions")
    options = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

    listing, violations = dist_violations(options.directory, version)
    print("\n".join(listing))
    if violations:
        print("Distribution check failed:\n" + "\n".join(violations), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
