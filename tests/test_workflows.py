"""GitHub Actions 워크플로가 지켜야 할 줄을 확인한다."""

import pathlib
import re
import tomllib
from collections.abc import Callable

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
ALLOWED_ACTIONS = {"actions/checkout", "astral-sh/setup-uv"}
PUBLISH_JOBS = {"publish-testpypi", "publish-pypi"}


def workflow_texts() -> dict[str, str]:
    """워크플로 파일 이름별 본문을 돌려준다."""
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(WORKFLOWS.glob("*.yaml"))}


def top_level_permissions_are_empty() -> list[str]:
    """최상위 permissions가 빈 값이 아닌 워크플로를 돌려준다."""
    return [
        f"{name}: 최상위 permissions가 빈 값이 아님"
        for name, text in workflow_texts().items()
        if not re.search(r"(?m)^permissions: \{\}$", text)
    ]


def job_blocks(text: str) -> dict[str, str]:
    """jobs 아래 작업 이름별 본문을 돌려준다."""
    blocks: dict[str, str] = {}
    current = ""
    for line in text.partition("\njobs:\n")[2].splitlines():
        heading = re.fullmatch(r"  ([A-Za-z0-9_-]+):", line)
        if heading:
            current = heading[1]
            blocks[current] = ""
        elif current:
            blocks[current] += line + "\n"
    return blocks


def job_permissions(job: str) -> list[str]:
    """작업 본문의 permissions 항목을 돌려준다."""
    found = re.search(r"(?m)^    permissions:\n((?:      \S.*\n)+)", job)
    return [line.strip() for line in found[1].splitlines()] if found else []


def id_token_is_for_publish_jobs_only() -> list[str]:
    """배포 작업만 id-token을 받고 나머지는 읽기 권한만 받는지 본다."""
    violations: list[str] = []
    found_publish_jobs: set[str] = set()
    for name, text in workflow_texts().items():
        for job_name, job in job_blocks(text).items():
            is_publish_job = name == "publish.yaml" and job_name in PUBLISH_JOBS
            if is_publish_job:
                found_publish_jobs.add(job_name)
            expected = ["id-token: write"] if is_publish_job else ["contents: read"]
            permissions = job_permissions(job)
            if permissions != expected:
                violations.append(f"{name}의 {job_name}: 권한이 {expected}가 아님: {permissions}")
    if found_publish_jobs != PUBLISH_JOBS:
        violations.append(f"publish.yaml: 배포 작업이 {sorted(PUBLISH_JOBS)}가 아님: {sorted(found_publish_jobs)}")
    return violations


def step_blocks(job: str) -> list[str]:
    """작업 본문을 단계별로 나눈다."""
    return re.split(r"(?m)^      - ", job.partition("    steps:\n")[2])[1:]


def steps_using(action: str, text: str) -> list[tuple[str, str]]:
    """액션을 쓰는 단계를 (작업 이름, 단계 본문)으로 돌려준다."""
    return [
        (job_name, step)
        for job_name, job in job_blocks(text).items()
        for step in step_blocks(job)
        if step.startswith(f"uses: {action}@")
    ]


def checkout_does_not_persist_credentials() -> list[str]:
    """자격 증명을 남기는 checkout 단계를 돌려준다."""
    violations: list[str] = []
    for name, text in workflow_texts().items():
        steps = steps_using("actions/checkout", text)
        if len(steps) != text.count("actions/checkout@"):
            violations.append(f"{name}: checkout 단계를 모두 찾지 못함")
        violations.extend(
            f"{name}의 {job_name}: checkout에 persist-credentials: false가 없음"
            for job_name, step in steps
            if not re.search(r"(?m)^          persist-credentials: false$", step)
        )
    return violations


def publish_jobs() -> dict[str, str]:
    """배포 워크플로에서 색인에 올리는 작업의 본문을 돌려준다."""
    jobs = job_blocks(workflow_texts()["publish.yaml"])
    return {name: jobs.get(name, "") for name in sorted(PUBLISH_JOBS)}


def environment_matches_index() -> list[str]:
    """색인과 다른 environment를 쓰는 배포 작업을 돌려준다."""
    expected = {"publish-testpypi": "testpypi", "publish-pypi": "pypi"}
    return [
        f"{name}: environment가 {expected[name]}가 아님"
        for name, job in publish_jobs().items()
        if not re.search(rf"(?m)^    environment: {expected[name]}$", job)
    ]


def workflows_use_no_stored_token() -> list[str]:
    """저장해 둔 비밀값이나 색인 토큰을 쓰는 워크플로를 돌려준다."""
    pattern = r"secrets\.\w+|PYPI_TOKEN|UV_PUBLISH_(?:TOKEN|USERNAME|PASSWORD)"
    return [
        f"{name}: 비밀값이나 색인 토큰을 씀: {sorted(set(found))}"
        for name, text in workflow_texts().items()
        if (found := re.findall(pattern, text))
    ]


def publish_commands_lacking(required: dict[str, str]) -> list[str]:
    """배포 작업의 uv publish 명령에서 빠진 인자를 돌려준다."""
    violations: list[str] = []
    jobs = publish_jobs()
    for name, argument in required.items():
        commands = re.findall(r"(?m)^.*\buv publish\b.*$", jobs[name])
        if len(commands) != 1:
            violations.append(f"{name}: uv publish 명령이 하나가 아님: {commands}")
        violations.extend(f"{name}: uv publish에 {argument} 인자가 없음" for command in commands if argument not in command)
    return violations


def publish_always_uses_trusted_publishing() -> list[str]:
    """Trusted Publishing을 강제하지 않는 배포 명령을 돌려준다."""
    return publish_commands_lacking(dict.fromkeys(PUBLISH_JOBS, "--trusted-publishing always"))


def only_testpypi_job_overrides_publish_url() -> list[str]:
    """TestPyPI 작업만 올릴 주소를 바꾸는지 본다."""
    violations = publish_commands_lacking({"publish-testpypi": "--publish-url https://test.pypi.org/legacy/"})
    if "--publish-url" in publish_jobs()["publish-pypi"]:
        violations.append("publish-pypi: 기본 색인이 아닌 주소로 올림")
    return violations


def publish_checks_uploaded_files_per_index() -> list[str]:
    """이미 올라간 파일을 색인별 주소로 확인하지 않는 배포 명령을 돌려준다."""
    return publish_commands_lacking(
        {
            "publish-testpypi": "--check-url https://test.pypi.org/simple/",
            "publish-pypi": "--check-url https://pypi.org/simple/",
        }
    )


def setup_uv_steps(name: str) -> list[tuple[str, str]]:
    """워크플로의 setup-uv 단계를 (작업 이름, 단계 본문)으로 돌려준다."""
    text = workflow_texts()[name]
    steps = steps_using("astral-sh/setup-uv", text)
    assert len(steps) == text.count("astral-sh/setup-uv@"), f"{name}: setup-uv 단계를 모두 찾지 못함"
    return steps


def publish_workflow_disables_uv_cache() -> list[str]:
    """배포 워크플로에서 캐시를 끄지 않은 setup-uv 단계를 돌려준다."""
    return [
        f"{job_name}: setup-uv에 enable-cache: false가 없음"
        for job_name, step in setup_uv_steps("publish.yaml")
        if not re.search(r"(?m)^          enable-cache: false$", step)
    ]


def uv_versions(name: str) -> list[str]:
    """워크플로의 setup-uv 단계마다 고정한 uv 버전을 돌려준다. 고정하지 않은 단계는 빈 문자열이다."""
    versions: list[str] = []
    for _, step in setup_uv_steps(name):
        found = re.search(r'(?m)^          version: "(\d+\.\d+\.\d+)"$', step)
        versions.append(found[1] if found else "")
    return versions


def publish_workflow_pins_same_uv_version_as_ci() -> list[str]:
    """배포 워크플로의 uv 버전이 CI와 같은 한 값으로 고정됐는지 본다."""
    ci_versions = set(uv_versions("ci.yaml"))
    if len(ci_versions) != 1 or "" in ci_versions:
        return [f"ci.yaml: uv 버전을 한 값으로 고정하지 않음: {sorted(ci_versions)}"]
    return [
        f"publish.yaml: uv 버전이 CI의 {sorted(ci_versions)}와 다름: {version or '고정 안 함'}"
        for version in uv_versions("publish.yaml")
        if version not in ci_versions
    ]


def test_workflows_use_only_checkout_and_setup_uv_pinned_by_sha() -> None:
    """액션은 checkout과 setup-uv뿐이고 둘 다 커밋 SHA로 고정한다."""
    violations: list[str] = []
    seen: set[str] = set()
    for name, text in workflow_texts().items():
        for reference in re.findall(r"(?m)^\s*(?:- )?uses:\s*(\S+)", text):
            action, _, revision = reference.partition("@")
            seen.add(action)
            if action not in ALLOWED_ACTIONS:
                violations.append(f"{name}: 허용하지 않는 액션 {reference}")
            elif not re.fullmatch(r"[0-9a-f]{40}", revision):
                violations.append(f"{name}: 커밋 SHA로 고정하지 않은 액션 {reference}")

    assert not violations, "워크플로 액션 위반:\n" + "\n".join(violations)
    assert seen == ALLOWED_ACTIONS, f"쓰는 액션이 checkout과 setup-uv가 아님: {sorted(seen)}"


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(top_level_permissions_are_empty, id="top-level-empty"),
        pytest.param(id_token_is_for_publish_jobs_only, id="id-token-publish-jobs-only"),
        pytest.param(checkout_does_not_persist_credentials, id="checkout-no-persist-credentials"),
    ],
)
def test_workflow_permissions_are_least_privilege(check: Callable[[], list[str]]) -> None:
    """워크플로와 작업은 필요한 권한만 받는다."""
    violations = check()

    assert not violations, "워크플로 권한 위반:\n" + "\n".join(violations)


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(environment_matches_index, id="environment-per-index"),
        pytest.param(workflows_use_no_stored_token, id="no-pypi-token"),
        pytest.param(publish_always_uses_trusted_publishing, id="trusted-publishing-always"),
        pytest.param(only_testpypi_job_overrides_publish_url, id="testpypi-publish-url"),
        pytest.param(publish_checks_uploaded_files_per_index, id="check-url"),
        pytest.param(publish_workflow_disables_uv_cache, id="cache-disabled"),
        pytest.param(publish_workflow_pins_same_uv_version_as_ci, id="uv-version-pinned-same-as-ci"),
    ],
)
def test_r035_publish_jobs_are_hardened(check: Callable[[], list[str]]) -> None:
    """R-035: 배포 작업은 토큰 없이 Trusted Publishing으로만 올린다."""
    violations = check()

    assert not violations, "배포 워크플로 위반:\n" + "\n".join(violations)


def test_r008_ci_matrix_matches_python_classifiers() -> None:
    """R-008: CI 매트릭스는 분류자의 Python 버전과 같고 가장 낮은 값이 지원 하한이다."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    prefix = "Programming Language :: Python :: "
    classified = {name.removeprefix(prefix) for name in project["classifiers"] if name.startswith(prefix + "3.")}
    found = re.search(r"(?m)^        python-version: \[(.+)\]$", workflow_texts()["ci.yaml"])
    assert found is not None, "ci.yaml에 python-version 매트릭스가 없음"
    matrix = re.findall(r'"(\d+\.\d+)"', found[1])

    assert set(matrix) == classified, f"CI 매트릭스 {sorted(matrix)}가 분류자 {sorted(classified)}와 다름"
    lowest = min(matrix, key=lambda version: [int(part) for part in version.split(".")])
    assert project["requires-python"] == f">={lowest}", f"매트릭스 최솟값({lowest})이 지원 하한과 다름"
