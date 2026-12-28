import json
import re
from pathlib import Path
from typing import Any
from typing import cast

import pytest
import yaml

from tests.util import normalize_ci_session_name
from tests.util import registered_nox_sessions
from tests.util import templates_matching


_SUPPORTED_GITHUB_RUNNERS = {
    "ubuntu-24.04",
    "ubuntu-24.04-arm",
    "macos-15",
    "macos-15-intel",
    "windows-2022",
}
_VERSIONED_ACTION_REFERENCE = re.compile(r"^[^@]+@(?:v\d+(?:\.\d+)*|stable|release/v\d+)$")
_NOX_SESSION_PATTERN = re.compile(r"\bnox\s+-s\s+[\"']?([a-zA-Z0-9_.\-${}]+)[\"']?")


def _workflow(robust_demo: Path, name: str) -> dict[str, Any]:
    return yaml.safe_load((robust_demo / ".github/workflows" / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(argnames="robust_demo__is_setup", argvalues=[False], indirect=True, ids=["no-setup"])
class TestWorkflow:
    @pytest.mark.parametrize(argnames="robust_demo__add_rust_extension", argvalues=[False], indirect=True, ids=["base"])
    @pytest.mark.parametrize(
        argnames="robust_file__path__relative",
        argvalues=[path for path in templates_matching(".github/workflows/*.yml") if "rust" not in path.name],
        indirect=True,
        ids=lambda path: path.stem,
    )
    def test_workflow_basic_loading_with_python(self, robust_yaml: dict[str, Any]) -> None:
        assert robust_yaml

    @pytest.mark.parametrize(
        argnames="robust_demo__add_rust_extension", argvalues=[True], indirect=True, ids=["maturin"]
    )
    @pytest.mark.parametrize(
        argnames="robust_file__path__relative",
        argvalues=templates_matching(".github/workflows/*.yml"),
        indirect=True,
        ids=lambda path: path.stem,
    )
    def test_workflow_basic_loading_with_maturin(self, robust_yaml: dict[str, Any]) -> None:
        assert robust_yaml


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_python_abi", ["abi3", "cpython"], indirect=True)
def test_every_github_workflow_nox_session_exists_in_rendered_noxfile(robust_demo: Path) -> None:
    registered = registered_nox_sessions(robust_demo)
    invoked: set[str] = set()
    for workflow_file in sorted((robust_demo / ".github/workflows").glob("*.yml")):
        text = workflow_file.read_text(encoding="utf-8")
        for match in _NOX_SESSION_PATTERN.finditer(text):
            invoked.add(normalize_ci_session_name(match.group(1)))

    assert invoked
    assert invoked <= registered


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_release_check_is_read_only_and_covers_release_and_hotfix_prs(robust_demo: Path) -> None:
    workflow = _workflow(robust_demo, "release-check.yml")
    expected_condition = (
        "github.event_name == 'workflow_dispatch' || "
        "startsWith(github.head_ref, 'release/') || startsWith(github.head_ref, 'hotfix/')"
    )

    assert (
        workflow["permissions"],
        workflow["jobs"]["release-check"]["if"],
        workflow["jobs"]["build"]["if"],
        workflow["jobs"]["release-notes"]["if"],
        workflow["jobs"]["build"]["uses"],
        workflow["jobs"]["build"]["with"],
    ) == (
        {"contents": "read"},
        expected_condition,
        expected_condition,
        expected_condition,
        "./.github/workflows/release-build.yml",
        {
            "ref": "${{ github.event.pull_request.head.sha || github.sha }}",
            "artifact-prefix": "review",
        },
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_release_publish_orders_tag_validation_build_publication_and_release_page(robust_demo: Path) -> None:
    workflow = cast("dict[object, object]", _workflow(robust_demo, "release-publish.yml"))
    triggers = workflow.get("on", workflow.get(True))
    jobs = cast("dict[str, dict[str, Any]]", workflow["jobs"])

    assert (
        triggers,
        workflow["permissions"],
        jobs["build"]["needs"],
        jobs["release-notes"]["needs"],
        jobs["publish-python"]["needs"],
        jobs["publish-python"]["environment"],
        jobs["publish-python"]["permissions"],
        jobs["publish-python"]["if"],
        jobs["release-page"]["permissions"],
        jobs["release-page"]["steps"][-1]["env"],
    ) == (
        {"push": {"tags": ["v*"]}},
        {"contents": "read"},
        "release-check-tag",
        "release-check-tag",
        ["release-check-tag", "build", "release-notes"],
        "pypi",
        {"contents": "read", "id-token": "write"},
        "${{ !contains(github.ref_name, '-rc.') }}",
        {"contents": "write"},
        {"GH_TOKEN": "${{ github.token }}"},
    )
    check_workflow = cast("dict[object, object]", _workflow(robust_demo, "release-check.yml"))
    check_triggers = cast("dict[str, object]", check_workflow.get("on", check_workflow.get(True)))
    assert "workflow_dispatch" in check_triggers
    assert "!cancelled()" in jobs["release-page"]["if"]
    assert "--prerelease" in jobs["release-page"]["steps"][-1]["run"]
    assert "release-bundle/SHA256SUMS" in jobs["release-page"]["steps"][-1]["run"]
    assert set(jobs).isdisjoint({"publish-testpypi", "check-testpypi-sdist", "check-testpypi-wheel"})


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
def test_release_publish_optional_rust_jobs_match_flag(
    robust_demo: Path,
    robust_demo__publish_rust_package: bool,
) -> None:
    jobs = _workflow(robust_demo, "release-publish.yml")["jobs"]
    build_jobs = _workflow(robust_demo, "release-build.yml")["jobs"]

    assert (
        "publish-rust" in jobs,
        "check-rust-semver" in jobs,
        "package-rust" in build_jobs,
    ) == (
        robust_demo__publish_rust_package,
        robust_demo__publish_rust_package,
        robust_demo__publish_rust_package,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_release_publish_runs_pypi_and_crates_independently_before_release_page(robust_demo: Path) -> None:
    jobs = _workflow(robust_demo, "release-publish.yml")["jobs"]

    assert (
        jobs["publish-python"]["needs"],
        jobs["publish-rust"]["needs"],
        jobs["publish-rust"]["environment"],
        jobs["publish-rust"]["permissions"],
        jobs["publish-rust"]["if"],
        jobs["publish-rust"]["steps"][-1]["run"],
        {"publish-python", "publish-rust"} <= set(jobs["release-page"]["needs"]),
    ) == (
        ["release-check-tag", "build", "release-notes", "check-rust-semver"],
        ["release-check-tag", "build", "release-notes", "check-rust-semver"],
        "crates-io",
        {"contents": "read", "id-token": "write"},
        "${{ !contains(github.ref_name, '-rc.') }}",
        "uv run --locked --only-group automation nox -s publish-rust",
        True,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_release_publish_has_no_pat_or_app_credentials_and_fetches_main_ancestry(robust_demo: Path) -> None:
    workflow = _workflow(robust_demo, "release-publish.yml")
    workflow_text = json.dumps(workflow).upper()
    validate = workflow["jobs"]["release-check-tag"]
    fetch = next(step for step in validate["steps"] if step["name"] == "Fetch main release ancestry")
    check_step = next(
        step for step in validate["steps"] if step["name"] == "Validate release metadata, locks, and annotated tag"
    )

    assert all(marker not in workflow_text for marker in ("PERSONAL_ACCESS_TOKEN", "APP_PRIVATE_KEY", "APP_ID"))
    assert (validate["steps"][0]["with"]["fetch-depth"], fetch["run"]) == (
        0,
        "git fetch origin main:refs/remotes/origin/main --tags",
    )
    assert "nox -s release-check -- --tag" in check_step["run"]
    assert "--expected-sha" not in check_step["run"]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    "old_workflow", ["prepare-release.yml", "release-python.yml", "finalize-release.yml", "release-publish-v2.yml"]
)
def test_old_release_workflows_are_removed(robust_demo: Path, old_workflow: str) -> None:
    assert not (robust_demo / ".github/workflows" / old_workflow).exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_pure_python_release_build_runs_in_single_combined_job(robust_demo: Path) -> None:
    jobs = _workflow(robust_demo, "release-build.yml")["jobs"]

    assert set(jobs) == {"release-bundle"}
    commands = [step["run"] for step in jobs["release-bundle"]["steps"] if "run" in step]
    assert any("nox -s build-python" in cmd for cmd in commands)
    assert any("nox -s release-bundle" in cmd for cmd in commands)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_release_build_uses_named_runners_and_assembles_bundle(robust_demo: Path) -> None:
    jobs = _workflow(robust_demo, "release-build.yml")["jobs"]
    matrix = jobs["build-python-wheel"]["strategy"]["matrix"]["include"]

    assert {entry["runner"] for entry in matrix} == _SUPPORTED_GITHUB_RUNNERS
    assert jobs["release-bundle"]["needs"] == ["build-python-sdist", "build-python-wheel"]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__min_python_version", ["3.12"], indirect=True)
@pytest.mark.parametrize("robust_demo__max_python_version", ["3.14"], indirect=True)
def test_python_matrices_follow_configured_version_bounds(robust_demo: Path) -> None:
    typecheck_matrix = _workflow(robust_demo, "typecheck-python.yml")["jobs"]["typecheck-python"]["strategy"]["matrix"][
        "python"
    ]
    test_jobs = _workflow(robust_demo, "test-python.yml")["jobs"]
    test_matrix = test_jobs["test-python"]["strategy"]["matrix"]["include"]

    assert typecheck_matrix == ["3.12", "3.13", "3.14"]
    assert [row["case"] for row in test_matrix] == [
        "linux-x64-py312",
        "linux-x64-py313",
        "linux-x64-py314",
        "macos-arm64-py314",
        "windows-x64-py314",
    ]
    assert test_jobs["coverage"]["needs"] == "test-python"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_workflows_cover_all_eight_core_targets_msrv_and_security(robust_demo: Path) -> None:
    build_rust = _workflow(robust_demo, "build-rust.yml")
    test_rust = _workflow(robust_demo, "test-rust.yml")
    security_rust = _workflow(robust_demo, "security-rust.yml")
    targets = [entry["target"] for entry in build_rust["jobs"]["build-rust"]["strategy"]["matrix"]["include"]]

    assert len(targets) == 8
    assert set(targets) == {
        "x86_64-unknown-linux-gnu",
        "x86_64-unknown-linux-musl",
        "aarch64-unknown-linux-gnu",
        "aarch64-unknown-linux-musl",
        "x86_64-apple-darwin",
        "aarch64-apple-darwin",
        "x86_64-pc-windows-msvc",
        "i686-pc-windows-msvc",
    }
    assert (
        test_rust["jobs"]["test-rust-msrv"]["name"],
        test_rust["jobs"]["test-rust-msrv"]["runs-on"],
        test_rust["jobs"]["test-rust-msrv"]["steps"][-1]["run"],
        security_rust["jobs"]["audit-rust"]["steps"][-1]["run"],
    ) == (
        "Test Rust MSRV 1.83",
        "ubuntu-24.04",
        "uv run --locked --only-group automation nox -s test-rust-msrv",
        "uv run --locked --only-group automation nox -s audit-rust",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize(
    "workflow_name",
    [path.name for path in templates_matching(".github/workflows/*.yml")],
)
def test_generated_workflow_actions_use_version_references_and_named_runners(
    robust_demo: Path,
    workflow_name: str,
) -> None:
    workflow = _workflow(robust_demo, workflow_name)
    references = [
        step["uses"].split(" #", maxsplit=1)[0]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if "uses" in step and not step["uses"].startswith("./")
    ]
    static_runners = {
        job["runs-on"]
        for job in workflow["jobs"].values()
        if isinstance(job.get("runs-on"), str) and not job["runs-on"].startswith("${{")
    }

    setup_uv_steps = [
        step
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
    ]

    assert (
        bool(references),
        all(_VERSIONED_ACTION_REFERENCE.fullmatch(reference) for reference in references),
        static_runners <= _SUPPORTED_GITHUB_RUNNERS,
        all(step.get("with", {}).get("enable-cache") is True for step in setup_uv_steps),
    ) == (True, True, True, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("workflow_name", ["release-check.yml", "release-build.yml", "release-publish.yml"])
def test_release_workflow_has_no_multiline_business_logic(robust_demo: Path, workflow_name: str) -> None:
    workflow = _workflow(robust_demo, workflow_name)
    run_commands = [step["run"] for job in workflow["jobs"].values() for step in job.get("steps", []) if "run" in step]

    assert all("\n" not in command for command in run_commands)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_dependabot_and_readthedocs_match_variant(
    robust_demo: Path,
    robust_demo__add_rust_extension: bool,
) -> None:
    dependabot = yaml.safe_load((robust_demo / ".github/dependabot.yml").read_text(encoding="utf-8"))
    ecosystems = [entry["package-ecosystem"] for entry in dependabot["updates"]]
    rtd = yaml.safe_load((robust_demo / ".readthedocs.yml").read_text(encoding="utf-8"))

    expected_ecosystems = (
        ["github-actions", "uv", "cargo", "pre-commit"]
        if robust_demo__add_rust_extension
        else ["github-actions", "uv", "pre-commit"]
    )
    assert ecosystems == expected_ecosystems
    assert (
        rtd["build"]["os"],
        "rust" in rtd["build"]["tools"],
        "build-docs -- --out-dir" in rtd["build"]["jobs"]["build"]["html"][0],
    ) == ("ubuntu-24.04", robust_demo__add_rust_extension, True)
