"""저장소 파일의 줄 끝 공백, 끝 줄바꿈, 크기를 확인한다."""

import pathlib
import shutil
import subprocess

import pytest

from tests._support import ROOT

MAX_BYTES = 500 * 1024


def listed_files() -> list[pathlib.Path]:
    """git이 추적하는 파일과, 추적하지 않지만 무시하지도 않는 파일을 돌려준다."""
    listing = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return [ROOT / name for name in listing.stdout.decode("utf-8").split("\0") if name]


def text_violations(text: str) -> list[str]:
    """줄 끝 공백과 끝 줄바꿈 위반 사유를 돌려준다."""
    reasons = [
        f"{number}번째 줄 끝에 공백이 있음" for number, line in enumerate(text.splitlines(), start=1) if line != line.rstrip()
    ]
    if text and (not text.endswith("\n") or text.endswith(("\n\n", "\n\r\n"))):
        reasons.append("끝 줄바꿈이 하나가 아님")
    return reasons


def test_tracked_files_pass_hygiene_checks() -> None:
    """모든 파일은 500 KB 이하이고, Python이 아닌 텍스트 파일은 공백 규칙을 지킨다."""
    if shutil.which("git") is None:
        pytest.skip("git 명령이 없어 파일 목록을 얻을 수 없음")
    if not (ROOT / ".git").exists():
        pytest.skip(".git이 없는 사본(예: GitHub 소스 묶음)이라 파일 목록을 얻을 수 없음")

    violations: list[str] = []
    for path in listed_files():
        # 심볼릭 링크는 가리키는 파일에서 검사하므로 건너뛴다.
        # 작업 트리에서 지웠지만 아직 색인에 남은 파일도 건너뛴다.
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        data = path.read_bytes()
        if len(data) > MAX_BYTES:
            violations.append(f"{relative}: 500 KB를 넘음({len(data)}바이트)")
        # Python 파일의 공백과 끝 줄바꿈은 ruff가 맡는다.
        if path.suffix == ".py":
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        violations.extend(f"{relative}: {reason}" for reason in text_violations(text))

    assert not violations, "위생 검사 위반:\n" + "\n".join(violations)
