"""GitHub Actions 워크플로가 지켜야 할 줄을 확인한다."""

import re
from collections.abc import Callable

import pytest

from tests._support import ROOT, load_pyproject, pyproject_value, python_classifier_minors, workflow_files

ALLOWED_ACTIONS = {"actions/checkout", "astral-sh/setup-uv"}
PUBLISH_JOBS = {"publish-testpypi", "publish-pypi"}
# 문서가 CI의 uv 버전을 적는 꼴이다. 「CI는 uv 0.13.10을 쓴다」처럼 버전 뒤에 조사가 붙는다.
DOCUMENTED_CI_UV_VERSION = re.compile(r"CI는 uv (\d+\.\d+\.\d+)[을를] 쓴다")


def without_comments(text: str) -> str:
    """줄 전체 주석과 줄 끝 주석을 지운다. 공백 뒤의 #은 따옴표 안에 있어도 주석으로 본다."""
    return re.sub(r"(?m)(?:^|[ \t]+)#.*$", "", text)


def workflow_texts() -> dict[str, str]:
    """워크플로 파일 이름별 본문을 주석을 지운 채 돌려준다."""
    return {path.name: without_comments(path.read_text(encoding="utf-8")) for path in workflow_files()}


def workflow_text(name: str) -> str:
    """워크플로 파일 하나의 본문을 주석을 지운 채 돌려준다."""
    texts = workflow_texts()
    assert name in texts, f"워크플로 파일이 없음: {name}"
    return texts[name]


def top_level_permission_violations() -> list[str]:
    """최상위 permissions가 빈 값이 아닌 워크플로를 돌려준다."""
    return [
        f"{name}: 최상위 permissions가 빈 값이 아님"
        for name, text in workflow_texts().items()
        if not re.search(r"(?m)^permissions: \{\}$", text)
    ]


def child_blocks(text: str, key: str) -> dict[str, str]:
    """최상위 키 아래에서 두 칸 들여 쓴 이름별 본문을 돌려준다."""
    blocks: dict[str, str] = {}
    current = ""
    for line in text.partition(f"\n{key}:\n")[2].splitlines():
        if line and not line.startswith(" "):
            break
        heading = re.fullmatch(r"  ([A-Za-z0-9_-]+):", line)
        if heading:
            current = heading[1]
            blocks[current] = ""
        elif current:
            blocks[current] += line + "\n"
    return blocks


def job_blocks(text: str) -> dict[str, str]:
    """jobs 아래 작업 이름별 본문을 돌려준다."""
    return child_blocks(text, "jobs")


def job_condition(job: str) -> str:
    """작업의 if 조건을 공백 하나로 이어 한 줄로 돌려준다. 없으면 빈 문자열이다."""
    found = re.search(r"(?m)^    if:(.*\n(?:      .*\n)*)", job)
    return " ".join(found[1].removeprefix(" >-").split()) if found else ""


def job_permissions(job: str) -> list[str]:
    """작업 본문의 permissions 항목을 돌려준다."""
    found = re.search(r"(?m)^    permissions:\n((?:      \S.*\n)+)", job)
    return [line.strip() for line in found[1].splitlines()] if found else []


def job_permission_violations() -> list[str]:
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


def checkout_credential_violations() -> list[str]:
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
    jobs = job_blocks(workflow_text("publish.yaml"))
    return {name: jobs.get(name, "") for name in sorted(PUBLISH_JOBS)}


def environment_violations() -> list[str]:
    """색인과 다른 environment를 쓰는 배포 작업을 돌려준다."""
    expected = {"publish-testpypi": "testpypi", "publish-pypi": "pypi"}
    return [
        f"{name}: environment가 {expected[name]}가 아님"
        for name, job in publish_jobs().items()
        if not re.search(rf"(?m)^    environment: {expected[name]}$", job)
    ]


def stored_token_violations() -> list[str]:
    """저장해 둔 비밀값이나 색인 토큰을 쓰는 워크플로를 돌려준다."""
    pattern = r"\bsecrets\b\S*|PYPI_TOKEN|UV_PUBLISH_(?:TOKEN|USERNAME|PASSWORD)"
    return [
        f"{name}: 비밀값이나 색인 토큰을 씀: {sorted(set(found))}"
        for name, text in workflow_texts().items()
        if (found := re.findall(pattern, text))
    ]


def publish_argument_violations(required: dict[str, str]) -> list[str]:
    """배포 작업의 uv publish 명령에서 빠진 인자를 돌려준다."""
    violations: list[str] = []
    jobs = publish_jobs()
    for name, argument in required.items():
        commands = re.findall(r"(?m)^.*\buv publish\b.*$", jobs[name])
        if len(commands) != 1:
            violations.append(f"{name}: uv publish 명령이 하나가 아님: {commands}")
        violations.extend(f"{name}: uv publish에 {argument} 인자가 없음" for command in commands if argument not in command)
    return violations


def trusted_publishing_violations() -> list[str]:
    """Trusted Publishing을 강제하지 않는 배포 명령을 돌려준다."""
    return publish_argument_violations(dict.fromkeys(PUBLISH_JOBS, "--trusted-publishing always"))


def publish_url_violations() -> list[str]:
    """TestPyPI 작업만, 그것도 명령 인자로만 올릴 주소를 바꾸는지 본다."""
    violations = publish_argument_violations({"publish-testpypi": "--publish-url https://test.pypi.org/legacy/"})
    if "--publish-url" in publish_jobs()["publish-pypi"]:
        violations.append("publish-pypi: 기본 색인이 아닌 주소로 올림")
    # 환경 변수는 최상위 env에 두어도 publish-pypi 작업에 닿으므로 파일 전체에서 막는다.
    if "UV_PUBLISH_URL" in workflow_text("publish.yaml"):
        violations.append("publish.yaml: UV_PUBLISH_URL로 올릴 주소를 바꿈")
    return violations


def check_url_violations() -> list[str]:
    """이미 올라간 파일을 색인별 주소로 확인하지 않는 배포 명령을 돌려준다."""
    return publish_argument_violations(
        {
            "publish-testpypi": "--check-url https://test.pypi.org/simple/",
            "publish-pypi": "--check-url https://pypi.org/simple/",
        }
    )


def setup_uv_steps(name: str) -> list[tuple[str, str]]:
    """워크플로의 setup-uv 단계를 (작업 이름, 단계 본문)으로 돌려준다."""
    text = workflow_text(name)
    steps = steps_using("astral-sh/setup-uv", text)
    assert len(steps) == text.count("astral-sh/setup-uv@"), f"{name}: setup-uv 단계를 모두 찾지 못함"
    return steps


def uv_cache_violations() -> list[str]:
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


def uv_version_violations() -> list[str]:
    """배포 워크플로의 uv 버전이 CI와 같은 한 값으로 고정됐는지 본다."""
    ci_versions = set(uv_versions("ci.yaml"))
    if len(ci_versions) != 1 or "" in ci_versions:
        return [f"ci.yaml: uv 버전을 한 값으로 고정하지 않음: {sorted(ci_versions)}"]
    return [
        f"publish.yaml: uv 버전이 CI의 {sorted(ci_versions)}와 다름: {version or '고정 안 함'}"
        for version in uv_versions("publish.yaml")
        if version not in ci_versions
    ]


def uv_checksum_violations() -> list[str]:
    """CI와 배포 워크플로에서 uv 체크섬을 적지 않았거나 강제하지 않는 setup-uv 단계를 돌려준다.

    모든 단계가 같은 uv 버전을 받으므로 체크섬도 한 값이어야 한다.
    """
    violations: list[str] = []
    checksums: set[str] = set()
    for name in ("ci.yaml", "publish.yaml"):
        for job_name, step in setup_uv_steps(name):
            found = re.search(r'(?m)^          checksum: "([0-9a-f]{64})"$', step)
            if found:
                checksums.add(found[1])
            else:
                violations.append(f"{name}의 {job_name}: setup-uv에 SHA-256 checksum이 없음")
            if not re.search(r'(?m)^          require-checksums: "true"$', step):
                violations.append(f'{name}의 {job_name}: setup-uv에 require-checksums: "true"가 없음')
    if len(checksums) > 1:
        violations.append(f"setup-uv 단계의 checksum이 한 값이 아님: {sorted(checksums)}")
    return violations


def artifact_name_violations() -> list[str]:
    """배포물 이름과 SHA-256 목록을 env로 받지 않거나 이름을 다시 검사하지 않는 배포 작업을 돌려준다."""
    build_patterns = re.findall(r"(?m)^ +name_pattern='(.+)'$", job_blocks(workflow_text("publish.yaml")).get("build", ""))
    if len(build_patterns) != 1:
        return [f"build: 배포물 이름 무늬가 하나가 아님: {build_patterns}"]
    violations: list[str] = []
    for name, job in publish_jobs().items():
        for output in ("wheel_name", "sdist_name", "sha256sums"):
            expression = rf"needs\.build\.outputs\.{output}\b"
            uses = re.findall(rf"(?m)^.*{expression}.*$", job)
            if not uses or not all(re.fullmatch(rf" +[A-Z0-9_]+: \$\{{\{{ {expression} \}}\}}", line) for line in uses):
                violations.append(f"{name}: {output} 출력을 env로만 넘기지 않음")
        if re.findall(r"(?m)^ +name_pattern='(.+)'$", job) != build_patterns:
            violations.append(f"{name}: 배포물 이름 무늬가 build 작업과 다름")
        if not 0 <= job.find("=~ ${name_pattern}") < job.find("base64 -d"):
            violations.append(f"{name}: 파일을 쓰기 전에 배포물 이름을 다시 검사하지 않음")
    return violations


def concurrency_violations() -> list[str]:
    """배포 워크플로가 실행을 묶어 줄 세우되 도는 실행은 끊지 않는지 본다."""
    found = re.search(r"(?m)^concurrency:\n((?:  \S.*\n)+)", workflow_text("publish.yaml"))
    settings = [line.strip() for line in found[1].splitlines()] if found else []
    violations: list[str] = []
    if not any(re.fullmatch(r"group: \S.*", line) for line in settings):
        violations.append("publish.yaml: 최상위 concurrency에 group이 없음")
    if "cancel-in-progress: false" not in settings:
        violations.append("publish.yaml: 최상위 concurrency에 cancel-in-progress: false가 없음")
    return violations


# R-052: 확장자가 `.yml`인 워크플로도 본다. 고치기 전에는 `.yaml`만 읽었다.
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
    assert seen <= ALLOWED_ACTIONS, f"checkout과 setup-uv가 아닌 액션을 씀: {sorted(seen - ALLOWED_ACTIONS)}"


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(top_level_permission_violations, id="top-level-empty"),
        pytest.param(job_permission_violations, id="id-token-publish-jobs-only"),
        pytest.param(checkout_credential_violations, id="checkout-no-persist-credentials"),
    ],
)
def test_workflow_permissions_are_least_privilege(check: Callable[[], list[str]]) -> None:
    """워크플로와 작업은 필요한 권한만 받는다."""
    violations = check()

    assert not violations, "워크플로 권한 위반:\n" + "\n".join(violations)


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(environment_violations, id="environment-per-index"),
        pytest.param(stored_token_violations, id="no-pypi-token"),
        pytest.param(trusted_publishing_violations, id="trusted-publishing-always"),
        pytest.param(publish_url_violations, id="testpypi-publish-url"),
        pytest.param(check_url_violations, id="check-url"),
        pytest.param(uv_cache_violations, id="cache-disabled"),
        pytest.param(uv_version_violations, id="uv-version-pinned-same-as-ci"),
        # R-068: CI의 setup-uv 단계에는 checksum이 없어, 알려진 체크섬 목록에 없는 uv를 확인 없이 받았다.
        pytest.param(uv_checksum_violations, id="uv-checksum-required"),
        pytest.param(artifact_name_violations, id="artifact-names-revalidated"),
        pytest.param(concurrency_violations, id="concurrency-group"),
    ],
)
def test_r035_publish_jobs_are_hardened(check: Callable[[], list[str]]) -> None:
    """R-035: 배포 작업은 토큰 없이 Trusted Publishing으로만 올린다."""
    violations = check()

    assert not violations, "배포 워크플로 위반:\n" + "\n".join(violations)


def test_publish_workflow_triggers_only_on_dispatch_label_and_version_tags() -> None:
    """배포 워크플로는 손 실행, PR 라벨 붙이기, v 태그 push로만 열린다."""
    text = workflow_text("publish.yaml")
    triggers = {
        name: [line.strip() for line in body.splitlines() if line.strip()] for name, body in child_blocks(text, "on").items()
    }

    assert set(triggers) == {"workflow_dispatch", "pull_request", "push"}, f"트리거가 세 가지가 아님: {sorted(triggers)}"
    assert triggers["pull_request"] == ["types: [labeled]"], f"PR이 라벨 붙이기에만 열리지 않음: {triggers['pull_request']}"
    assert not any(line.startswith("branches") for line in triggers["push"]), f"push가 브랜치에도 열림: {triggers['push']}"
    assert triggers["push"] == ['tags: ["v*"]'], f"push가 v 태그에만 열리지 않음: {triggers['push']}"
    assert "pull_request_target" not in text, "pull_request_target을 씀"


def test_build_job_runs_pull_request_only_for_testpypi_label_from_same_repository() -> None:
    """build 작업은 PR 이벤트에서 같은 저장소 PR에 testpypi-publish 라벨을 붙였을 때만 돈다."""
    condition = job_condition(job_blocks(workflow_text("publish.yaml")).get("build", ""))
    pull_request_clause = (
        "(github.event_name == 'pull_request'"
        " && github.event.label.name == 'testpypi-publish'"
        " && github.event.pull_request.head.repo.full_name == github.repository)"
    )

    assert pull_request_clause in condition, f"PR 조건에 라벨이나 같은 저장소 확인이 없음: {condition}"
    assert condition.count("'pull_request'") == 1, f"PR 이벤트를 받는 조건이 하나가 아님: {condition}"


def test_tag_push_build_compares_tag_with_project_version() -> None:
    """태그 push 때만 도는 build 단계가 태그와 프로젝트 버전을 비교한다."""
    steps = [
        step
        for step in step_blocks(job_blocks(workflow_text("publish.yaml")).get("build", ""))
        if re.search(r"(?m)^        if: github\.event_name == 'push'$", step)
    ]

    assert len(steps) == 1, f"태그 push 때만 도는 build 단계가 하나가 아님: {len(steps)}개"
    assert "uv version --short" in steps[0], "태그 확인 단계가 프로젝트 버전을 읽지 않음"
    assert "GITHUB_REF_NAME" in steps[0], "태그 확인 단계가 태그 이름을 보지 않음"


def test_publish_build_checks_distributions_before_passing_them_on() -> None:
    """배포 build 작업은 배포물을 만든 뒤 파일 목록을 검사하고 배포물마다 설치본 스모크를 돌린 다음에야 작업 출력을 쓴다.

    배포 작업은 작업 출력으로 받은 배포물을 그대로 올리므로, 두 검사가 출력 단계보다 뒤에 있으면 검사하지 않은 파일이 올라간다.
    파일 목록 검사는 개발 의존을 깔지 않고 돌린다. 스모크 반복은 한 번만 실패해도 멈추고, 실패를 삼키는 단계는 없다.
    """
    job = job_blocks(workflow_text("publish.yaml")).get("build", "")
    steps = step_blocks(job)
    # 단계마다 그 단계 본문에 모두 들어 있어야 하는 글이다. 줄 머리의 들여쓰기에는 기대지 않는다.
    markers = {
        "빌드": ("uv build --no-sources",),
        "파일 목록 검사": ("uv run --no-project python tools/check_dist.py dist",),
        # wheel과 sdist를 하나씩 새 환경에 설치해 돌린다.
        "설치본 스모크": (
            "for file in dist/*.whl dist/*.tar.gz; do",
            'uv run --isolated --no-project --with "${file}" python -I tools/smoke_installed.py',
        ),
        "작업 출력": ('>> "${GITHUB_OUTPUT}"',),
    }
    positions = {
        name: [index for index, step in enumerate(steps) if all(part in step for part in parts)]
        for name, parts in markers.items()
    }

    assert all(len(found) == 1 for found in positions.values()), f"build 작업에서 단계마다 하나씩 찾지 못함: {positions}"
    order = sorted(markers, key=lambda name: positions[name][0])
    assert order == list(markers), f"build 작업의 단계 순서가 빌드, 파일 목록 검사, 설치본 스모크, 작업 출력이 아님: {order}"
    smoke = steps[positions["설치본 스모크"][0]]
    assert re.search(r"(?m)^\s*set -euo pipefail$", smoke), f"설치본 스모크 단계에 set -euo pipefail이 없음:\n{smoke}"
    assert "|| true" not in job, "build 작업에 실패를 삼키는 || true가 있음"


def test_publish_jobs_verify_checksums_before_uploading() -> None:
    """배포 작업은 올리기 전에 되살린 배포물의 SHA-256을 확인한다."""
    violations = [
        f"{name}: uv publish 앞에 sha256sum -c가 없음"
        for name, job in publish_jobs().items()
        if not 0 <= job.find("sha256sum -c") < job.find("uv publish")
    ]

    assert not violations, "배포 워크플로 위반:\n" + "\n".join(violations)


def test_r008_ci_matrix_matches_python_classifiers() -> None:
    """R-008: CI 매트릭스는 분류자의 Python 버전과 같고 가장 낮은 값이 지원 하한이다."""
    pyproject = load_pyproject()
    requires_python = pyproject_value(pyproject, "project", "requires-python")
    classified = python_classifier_minors(pyproject)
    found = re.search(r"(?m)^        python-version: \[(.+)\]$", workflow_text("ci.yaml"))
    assert found is not None, "ci.yaml에 python-version 매트릭스가 없음"
    matrix = re.findall(r'"(\d+\.\d+)"', found[1])

    assert set(matrix) == classified, f"CI 매트릭스 {sorted(matrix)}가 분류자 {sorted(classified)}와 다름"
    lowest = min(matrix, key=lambda version: [int(part) for part in version.split(".")])
    assert requires_python == f">={lowest}", f"매트릭스 최솟값({lowest})이 지원 하한과 다름: {requires_python}"


# R-044: 문서 사실 시험이 README의 uv 버전을 글자로 박아 두어 워크플로의 값과 견주지 않았다.
@pytest.mark.parametrize("document", ["README.md", "CHANGELOG.md"])
def test_docs_state_ci_uv_version_pinned_in_workflows(document: str) -> None:
    """README와 변경 기록이 「CI는 uv X를 쓴다」로 적은 X는 워크플로의 setup-uv 단계가 고정한 uv 버전과 같다."""
    pinned = {version for name in ("ci.yaml", "publish.yaml") for version in uv_versions(name)}
    stated = set(DOCUMENTED_CI_UV_VERSION.findall((ROOT / document).read_text(encoding="utf-8")))
    assert stated, f"{document}에 CI가 쓰는 uv 버전이 없음"

    assert stated == pinned, f"{document}의 uv 버전 {sorted(stated)}이 워크플로가 고정한 {sorted(pinned)}과 다름"
