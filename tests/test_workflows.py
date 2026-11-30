"""Check the rules the GitHub Actions workflows must follow."""

import re
from collections.abc import Callable

import pytest

from tests._support import ROOT, load_pyproject, pyproject_value, python_classifier_minors, workflow_files

ALLOWED_ACTIONS = {"actions/checkout", "astral-sh/setup-uv"}
PUBLISH_JOBS = {"publish-testpypi", "publish-pypi"}
# The PyPI job has one uv publish command for the stored token and one for Trusted Publishing.
PUBLISH_COMMAND_COUNTS = {"publish-testpypi": 1, "publish-pypi": 2}
SECRET_OR_INDEX_TOKEN = r"\bsecrets\b\S*|PYPI_TOKEN|UV_PUBLISH_(?:TOKEN|USERNAME|PASSWORD)"
# The only place a secret may appear: the env of the "Upload to PyPI" step of the publish-pypi job.
PYPI_TOKEN_ENV = "UV_PUBLISH_TOKEN: ${{ secrets.PYPI_TOKEN }}"
# The whole "Upload to PyPI" step with comments removed. It uses the stored token only when the secret is set and Trusted
# Publishing otherwise. The step is pinned line by line, so an added line (for example one that prints the token) fails.
PYPI_UPLOAD_STEP = (
    "name: Upload to PyPI\n"
    "        env:\n"
    f"          {PYPI_TOKEN_ENV}\n"
    "        run: |\n"
    "          set -euo pipefail\n"
    "\n"
    '          if [ -n "${UV_PUBLISH_TOKEN}" ]; then\n'
    "            uv publish --trusted-publishing never --check-url https://pypi.org/simple/ dist/*\n"
    "          else\n"
    "            unset UV_PUBLISH_TOKEN\n"
    "            uv publish --trusted-publishing always --check-url https://pypi.org/simple/ dist/*\n"
    "          fi\n"
)
# The "Upload to PyPI" step in the raw file, comments included, up to the next step or the end of the file.
RAW_PYPI_UPLOAD_STEP = re.compile(r"(?ms)^      - name: Upload to PyPI\n.*?(?=^      - |^  \S|\Z)")
# The form in which the documents state the CI uv version, for example "CI uses uv 0.13.10".
DOCUMENTED_CI_UV_VERSION = re.compile(r"CI uses uv (\d+\.\d+\.\d+)")


def without_comments(text: str) -> str:
    """Remove whole-line comments and trailing comments. A # after whitespace counts as a comment even inside quotes."""
    return re.sub(r"(?m)(?:^|[ \t]+)#.*$", "", text)


def workflow_texts() -> dict[str, str]:
    """Return the text of each workflow file by file name, with comments removed."""
    return {path.name: without_comments(path.read_text(encoding="utf-8")) for path in workflow_files()}


def workflow_text(name: str) -> str:
    """Return the text of one workflow file with comments removed."""
    texts = workflow_texts()
    assert name in texts, f"workflow file is missing: {name}"
    return texts[name]


def top_level_permission_violations() -> list[str]:
    """Return the workflows whose top-level permissions are not empty."""
    return [
        f"{name}: top-level permissions are not empty"
        for name, text in workflow_texts().items()
        if not re.search(r"(?m)^permissions: \{\}$", text)
    ]


def child_blocks(text: str, key: str) -> dict[str, str]:
    """Return the text of each name indented by two spaces under a top-level key."""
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
    """Return the text of each job name under jobs."""
    return child_blocks(text, "jobs")


def job_condition(job: str) -> str:
    """Return the if condition of a job joined into one line with single spaces. Return an empty string when there is none."""
    found = re.search(r"(?m)^    if:(.*\n(?:      .*\n)*)", job)
    return " ".join(found[1].removeprefix(" >-").split()) if found else ""


def job_permissions(job: str) -> list[str]:
    """Return the permissions entries of a job body."""
    found = re.search(r"(?m)^    permissions:\n((?:      \S.*\n)+)", job)
    return [line.strip() for line in found[1].splitlines()] if found else []


def job_permission_violations() -> list[str]:
    """Check that only the publish jobs get id-token and every other job gets read access only."""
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
                violations.append(f"{name}, job {job_name}: permissions are not {expected}: {permissions}")
    if found_publish_jobs != PUBLISH_JOBS:
        violations.append(f"publish.yaml: publish jobs are not {sorted(PUBLISH_JOBS)}: {sorted(found_publish_jobs)}")
    return violations


def step_blocks(job: str) -> list[str]:
    """Split a job body into steps."""
    return re.split(r"(?m)^      - ", job.partition("    steps:\n")[2])[1:]


def steps_using(action: str, text: str) -> list[tuple[str, str]]:
    """Return the steps that use the action as (job name, step body)."""
    return [
        (job_name, step)
        for job_name, job in job_blocks(text).items()
        for step in step_blocks(job)
        if step.startswith(f"uses: {action}@")
    ]


def checkout_credential_violations() -> list[str]:
    """Return the checkout steps that keep credentials."""
    violations: list[str] = []
    for name, text in workflow_texts().items():
        steps = steps_using("actions/checkout", text)
        if len(steps) != text.count("actions/checkout@"):
            violations.append(f"{name}: not every checkout step was found")
        violations.extend(
            f"{name}, job {job_name}: checkout has no persist-credentials: false"
            for job_name, step in steps
            if not re.search(r"(?m)^          persist-credentials: false$", step)
        )
    return violations


def publish_jobs() -> dict[str, str]:
    """Return the body of the jobs in the publish workflow that upload to an index."""
    jobs = job_blocks(workflow_text("publish.yaml"))
    return {name: jobs.get(name, "") for name in sorted(PUBLISH_JOBS)}


def environment_violations() -> list[str]:
    """Return the publish jobs whose environment differs from their index."""
    expected = {"publish-testpypi": "testpypi", "publish-pypi": "pypi"}
    return [
        f"{name}: environment is not {expected[name]}"
        for name, job in publish_jobs().items()
        if not re.search(rf"(?m)^    environment: {expected[name]}$", job)
    ]


def pypi_upload_step() -> str:
    """Return the body of the "Upload to PyPI" step of the publish-pypi job."""
    steps = [step for step in step_blocks(publish_jobs()["publish-pypi"]) if step.startswith("name: Upload to PyPI\n")]
    assert len(steps) == 1, f'publish-pypi: expected exactly one "Upload to PyPI" step: found {len(steps)}'
    return steps[0]


def stored_token_violations() -> list[str]:
    """Return the secrets and index tokens used anywhere but the PyPI token in the env of the PyPI upload step."""
    upload_step = pypi_upload_step()
    # Scan the raw files, comments included, so a secret cannot hide after a # inside a quoted string.
    raw = {path.name: path.read_text(encoding="utf-8") for path in workflow_files()}
    raw["publish.yaml"] = RAW_PYPI_UPLOAD_STEP.sub("", raw["publish.yaml"], count=1)
    violations = [
        f"{name}: uses secrets or index tokens outside the PyPI upload step: {sorted(set(found))}"
        for name, text in raw.items()
        if (found := re.findall(SECRET_OR_INDEX_TOKEN, text))
    ]
    env = re.search(r"(?m)^        env:\n((?:          \S.*\n)+)", upload_step)
    env_entries = [line.strip() for line in env[1].splitlines()] if env else []
    if env_entries != [PYPI_TOKEN_ENV]:
        violations.append(f"publish-pypi: the env of the upload step is not [{PYPI_TOKEN_ENV}]: {env_entries}")
    if (secrets := re.findall(r"\bsecrets\b\S*", upload_step)) != ["secrets.PYPI_TOKEN"]:
        violations.append(f"publish-pypi: the upload step does not use secrets.PYPI_TOKEN once and no other secret: {secrets}")
    return violations


def publish_argument_violations(required: dict[str, str]) -> list[str]:
    """Return the arguments missing from the uv publish commands of the publish jobs."""
    violations: list[str] = []
    jobs = publish_jobs()
    for name, argument in required.items():
        commands = re.findall(r"(?m)^.*\buv publish\b.*$", jobs[name])
        if len(commands) != PUBLISH_COMMAND_COUNTS[name]:
            violations.append(f"{name}: expected {PUBLISH_COMMAND_COUNTS[name]} uv publish commands: {commands}")
        violations.extend(f"{name}: uv publish has no {argument} argument" for command in commands if argument not in command)
    return violations


def trusted_publishing_violations() -> list[str]:
    """Check that TestPyPI forces Trusted Publishing and PyPI uses the token only when it is set, Trusted Publishing otherwise."""
    violations = publish_argument_violations({"publish-testpypi": "--trusted-publishing always"})
    if pypi_upload_step() != PYPI_UPLOAD_STEP:
        violations.append(
            "publish-pypi: the upload step is not exactly the pinned step that runs uv publish with --trusted-publishing"
            f" never when UV_PUBLISH_TOKEN is set and otherwise with --trusted-publishing always:\n{pypi_upload_step()}"
        )
    if (condition := job_condition(publish_jobs()["publish-pypi"])) != "github.event_name == 'push'":
        violations.append(f"publish-pypi: the job does not run only on a tag push: if {condition!r}")
    return violations


def publish_url_violations() -> list[str]:
    """Check that only the TestPyPI job changes the upload URL, and only through a command argument."""
    violations = publish_argument_violations({"publish-testpypi": "--publish-url https://test.pypi.org/legacy/"})
    if "--publish-url" in publish_jobs()["publish-pypi"]:
        violations.append("publish-pypi: uploads to a URL other than the default index")
    # An environment variable in the top-level env would reach the publish-pypi job too, so it is banned in the whole file.
    if "UV_PUBLISH_URL" in workflow_text("publish.yaml"):
        violations.append("publish.yaml: UV_PUBLISH_URL changes the upload URL")
    return violations


def check_url_violations() -> list[str]:
    """Return the publish commands that do not check already uploaded files against the URL of their index."""
    return publish_argument_violations(
        {
            "publish-testpypi": "--check-url https://test.pypi.org/simple/",
            "publish-pypi": "--check-url https://pypi.org/simple/",
        }
    )


def setup_uv_steps(name: str) -> list[tuple[str, str]]:
    """Return the setup-uv steps of a workflow as (job name, step body)."""
    text = workflow_text(name)
    steps = steps_using("astral-sh/setup-uv", text)
    assert len(steps) == text.count("astral-sh/setup-uv@"), f"{name}: not every setup-uv step was found"
    return steps


def uv_cache_violations() -> list[str]:
    """Return the setup-uv steps in the publish workflow that do not turn the cache off."""
    return [
        f"{job_name}: setup-uv has no enable-cache: false"
        for job_name, step in setup_uv_steps("publish.yaml")
        if not re.search(r"(?m)^          enable-cache: false$", step)
    ]


def uv_versions(name: str) -> list[str]:
    """Return the uv version pinned in each setup-uv step of a workflow. A step without a pin gives an empty string."""
    versions: list[str] = []
    for _, step in setup_uv_steps(name):
        found = re.search(r'(?m)^          version: "(\d+\.\d+\.\d+)"$', step)
        versions.append(found[1] if found else "")
    return versions


def uv_version_violations() -> list[str]:
    """Check that the uv version of the publish workflow is pinned to the same single value as CI."""
    ci_versions = set(uv_versions("ci.yaml"))
    if len(ci_versions) != 1 or "" in ci_versions:
        return [f"ci.yaml: uv version is not pinned to a single value: {sorted(ci_versions)}"]
    return [
        f"publish.yaml: uv version differs from the CI value {sorted(ci_versions)}: {version or 'not pinned'}"
        for version in uv_versions("publish.yaml")
        if version not in ci_versions
    ]


def uv_checksum_violations() -> list[str]:
    """Return the setup-uv steps in CI and the publish workflow that give no uv checksum or do not require it.

    Every step gets the same uv version, so the checksum must be a single value too.
    """
    violations: list[str] = []
    checksums: set[str] = set()
    for name in ("ci.yaml", "publish.yaml"):
        for job_name, step in setup_uv_steps(name):
            found = re.search(r'(?m)^          checksum: "([0-9a-f]{64})"$', step)
            if found:
                checksums.add(found[1])
            else:
                violations.append(f"{name}, job {job_name}: setup-uv has no SHA-256 checksum")
            if not re.search(r'(?m)^          require-checksums: "true"$', step):
                violations.append(f'{name}, job {job_name}: setup-uv has no require-checksums: "true"')
    if len(checksums) > 1:
        violations.append(f"setup-uv checksums are not a single value: {sorted(checksums)}")
    return violations


def artifact_name_violations() -> list[str]:
    """Return the publish jobs that miss env for the names and SHA-256 list or skip rechecking the names."""
    build_patterns = re.findall(r"(?m)^ +name_pattern='(.+)'$", job_blocks(workflow_text("publish.yaml")).get("build", ""))
    if len(build_patterns) != 1:
        return [f"build: expected exactly one distribution name pattern: {build_patterns}"]
    violations: list[str] = []
    for name, job in publish_jobs().items():
        for output in ("wheel_name", "sdist_name", "sha256sums"):
            expression = rf"needs\.build\.outputs\.{output}\b"
            uses = re.findall(rf"(?m)^.*{expression}.*$", job)
            if not uses or not all(re.fullmatch(rf" +[A-Z0-9_]+: \$\{{\{{ {expression} \}}\}}", line) for line in uses):
                violations.append(f"{name}: the {output} output is not passed through env only")
        if re.findall(r"(?m)^ +name_pattern='(.+)'$", job) != build_patterns:
            violations.append(f"{name}: distribution name pattern differs from the build job")
        if not 0 <= job.find("=~ ${name_pattern}") < job.find("base64 -d"):
            violations.append(f"{name}: distribution names are not rechecked before files are written")
    return violations


def concurrency_violations() -> list[str]:
    """Check that the publish workflow groups runs into a queue and does not cancel a running one."""
    found = re.search(r"(?m)^concurrency:\n((?:  \S.*\n)+)", workflow_text("publish.yaml"))
    settings = [line.strip() for line in found[1].splitlines()] if found else []
    violations: list[str] = []
    if not any(re.fullmatch(r"group: \S.*", line) for line in settings):
        violations.append("publish.yaml: top-level concurrency has no group")
    if "cancel-in-progress: false" not in settings:
        violations.append("publish.yaml: top-level concurrency has no cancel-in-progress: false")
    return violations


# R-052: Also check workflows with the `.yml` extension. Before the fix only `.yaml` was read.
def test_workflows_use_only_checkout_and_setup_uv_pinned_by_sha() -> None:
    """The only actions are checkout and setup-uv, and both are pinned to a commit SHA."""
    violations: list[str] = []
    seen: set[str] = set()
    for name, text in workflow_texts().items():
        for reference in re.findall(r"(?m)^\s*(?:- )?uses:\s*(\S+)", text):
            action, _, revision = reference.partition("@")
            seen.add(action)
            if action not in ALLOWED_ACTIONS:
                violations.append(f"{name}: action not allowed: {reference}")
            elif not re.fullmatch(r"[0-9a-f]{40}", revision):
                violations.append(f"{name}: action not pinned to a commit SHA: {reference}")

    assert not violations, "workflow action violations:\n" + "\n".join(violations)
    assert seen <= ALLOWED_ACTIONS, f"uses actions other than checkout and setup-uv: {sorted(seen - ALLOWED_ACTIONS)}"


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(top_level_permission_violations, id="top-level-empty"),
        pytest.param(job_permission_violations, id="id-token-publish-jobs-only"),
        pytest.param(checkout_credential_violations, id="checkout-no-persist-credentials"),
    ],
)
def test_workflow_permissions_are_least_privilege(check: Callable[[], list[str]]) -> None:
    """Workflows and jobs get only the permissions they need."""
    violations = check()

    assert not violations, "workflow permission violations:\n" + "\n".join(violations)


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(environment_violations, id="environment-per-index"),
        pytest.param(stored_token_violations, id="pypi-token-only-in-upload-step"),
        pytest.param(trusted_publishing_violations, id="token-or-trusted-publishing"),
        pytest.param(publish_url_violations, id="testpypi-publish-url"),
        pytest.param(check_url_violations, id="check-url"),
        pytest.param(uv_cache_violations, id="cache-disabled"),
        pytest.param(uv_version_violations, id="uv-version-pinned-same-as-ci"),
        # R-068: The CI setup-uv steps had no checksum, so a uv missing from the list of known checksums
        # was downloaded unchecked.
        pytest.param(uv_checksum_violations, id="uv-checksum-required"),
        pytest.param(artifact_name_violations, id="artifact-names-revalidated"),
        pytest.param(concurrency_violations, id="concurrency-group"),
    ],
)
def test_r035_publish_jobs_are_hardened(check: Callable[[], list[str]]) -> None:
    """R-035: TestPyPI uploads only through Trusted Publishing.

    PyPI uploads with the stored token while the secret exists and through Trusted Publishing otherwise.
    """
    violations = check()

    assert not violations, "publish workflow violations:\n" + "\n".join(violations)


def test_publish_workflow_triggers_only_on_dispatch_label_and_version_tags() -> None:
    """The publish workflow starts only on a manual run, a PR label, or a push of a v tag."""
    text = workflow_text("publish.yaml")
    triggers = {
        name: [line.strip() for line in body.splitlines() if line.strip()] for name, body in child_blocks(text, "on").items()
    }

    assert set(triggers) == {"workflow_dispatch", "pull_request", "push"}, (
        f"triggers are not the expected three: {sorted(triggers)}"
    )
    assert triggers["pull_request"] == ["types: [labeled]"], f"PR does not start on labeling only: {triggers['pull_request']}"
    assert not any(line.startswith("branches") for line in triggers["push"]), f"push also starts on branches: {triggers['push']}"
    assert triggers["push"] == ['tags: ["v*"]'], f"push does not start on v tags only: {triggers['push']}"
    assert "pull_request_target" not in text, "pull_request_target is used"


def test_build_job_runs_pull_request_only_for_testpypi_label_from_same_repository() -> None:
    """The build job runs on a PR event only when the testpypi-publish label is added to a PR from the same repository."""
    condition = job_condition(job_blocks(workflow_text("publish.yaml")).get("build", ""))
    pull_request_clause = (
        "(github.event_name == 'pull_request'"
        " && github.event.label.name == 'testpypi-publish'"
        " && github.event.pull_request.head.repo.full_name == github.repository)"
    )

    assert pull_request_clause in condition, f"PR condition lacks the label or same-repository check: {condition}"
    assert condition.count("'pull_request'") == 1, f"expected exactly one condition that accepts the PR event: {condition}"


def test_tag_push_build_compares_tag_with_project_version() -> None:
    """The build step that runs only on a tag push compares the tag with the project version."""
    steps = [
        step
        for step in step_blocks(job_blocks(workflow_text("publish.yaml")).get("build", ""))
        if re.search(r"(?m)^        if: github\.event_name == 'push'$", step)
    ]

    assert len(steps) == 1, f"expected exactly one build step that runs only on a tag push: found {len(steps)}"
    assert "uv version --short" in steps[0], "the tag check step does not read the project version"
    assert "GITHUB_REF_NAME" in steps[0], "the tag check step does not look at the tag name"


def test_publish_build_checks_distributions_before_passing_them_on() -> None:
    """The publish build job checks the distributions before it writes the job outputs.

    The job builds the distributions, checks the file list, and runs the installed-package smoke test for each one.
    The publish jobs upload the distributions they receive through job outputs as they are, so if either check
    comes after the output step, unchecked files get uploaded.
    The file list check runs without installing development dependencies.
    The smoke loop stops at the first failure, and no step swallows a failure.
    """
    job = job_blocks(workflow_text("publish.yaml")).get("build", "")
    steps = step_blocks(job)
    # The text that every part of each step must contain in its body.
    # It does not depend on the indentation at the start of a line.
    markers = {
        "build": ("uv build --no-sources",),
        "file list check": ("uv run --no-project python tools/check_dist.py dist",),
        # Install the wheel and the sdist one at a time into a fresh environment and run the check.
        "installed-package smoke test": (
            "for file in dist/*.whl dist/*.tar.gz; do",
            'uv run --isolated --no-project --with "${file}" python -I tools/smoke_installed.py',
        ),
        "job output": ('>> "${GITHUB_OUTPUT}"',),
    }
    positions = {
        name: [index for index, step in enumerate(steps) if all(part in step for part in parts)]
        for name, parts in markers.items()
    }

    assert all(len(found) == 1 for found in positions.values()), (
        f"did not find exactly one step for each marker in the build job: {positions}"
    )
    order = sorted(markers, key=lambda name: positions[name][0])
    assert order == list(markers), (
        f"the build job steps are not in the order build, file list check, installed-package smoke test, job output: {order}"
    )
    smoke = steps[positions["installed-package smoke test"][0]]
    assert re.search(r"(?m)^\s*set -euo pipefail$", smoke), (
        f"the installed-package smoke test step has no set -euo pipefail:\n{smoke}"
    )
    assert "|| true" not in job, "the build job has a || true that swallows failures"


def test_publish_jobs_verify_checksums_before_uploading() -> None:
    """Publish jobs verify the SHA-256 of the restored distributions before uploading."""
    violations = [
        f"{name}: no sha256sum -c before uv publish"
        for name, job in publish_jobs().items()
        if not 0 <= job.find("sha256sum -c") < job.find("uv publish")
    ]

    assert not violations, "publish workflow violations:\n" + "\n".join(violations)


def test_r008_ci_matrix_matches_python_classifiers() -> None:
    """R-008: The CI matrix equals the Python versions in the classifiers, and its lowest value is the support lower bound."""
    pyproject = load_pyproject()
    requires_python = pyproject_value(pyproject, "project", "requires-python")
    classified = python_classifier_minors(pyproject)
    found = re.search(r"(?m)^        python-version: \[(.+)\]$", workflow_text("ci.yaml"))
    assert found is not None, "ci.yaml has no python-version matrix"
    matrix = re.findall(r'"(\d+\.\d+)"', found[1])

    assert set(matrix) == classified, f"CI matrix {sorted(matrix)} differs from the classifiers {sorted(classified)}"
    lowest = min(matrix, key=lambda version: [int(part) for part in version.split(".")])
    assert requires_python == f">={lowest}", (
        f"lowest matrix value ({lowest}) differs from the support lower bound: {requires_python}"
    )


# R-044: The documentation facts test hard-coded the README uv version as text and did not compare it with the workflow value.
@pytest.mark.parametrize("document", ["README.md", "CHANGELOG.md"])
def test_docs_state_ci_uv_version_pinned_in_workflows(document: str) -> None:
    """The X that README and the changelog state as "CI uses uv X" equals the uv version pinned by the setup-uv steps."""
    pinned = {version for name in ("ci.yaml", "publish.yaml") for version in uv_versions(name)}
    stated = set(DOCUMENTED_CI_UV_VERSION.findall((ROOT / document).read_text(encoding="utf-8")))
    assert stated, f"{document} does not state the uv version CI uses"

    assert stated == pinned, (
        f"uv version {sorted(stated)} in {document} differs from the version the workflows pin, {sorted(pinned)}"
    )
