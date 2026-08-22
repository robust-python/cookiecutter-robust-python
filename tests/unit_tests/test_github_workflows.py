import json
import re
from pathlib import Path
from typing import Any
from typing import cast

import pytest
import yaml

from tests.util import templates_matching


_SUPPORTED_GITHUB_RUNNERS = {
    "ubuntu-latest",
    "ubuntu-24.04-arm",
    "macos-15",
    "macos-15-intel",
    "windows-latest",
}
_VERSIONED_ACTION_REFERENCE = re.compile(r"^[^@]+@(?:v\d+(?:\.\d+)*|stable|release/v\d+)$")


def _workflow(robust_demo: Path, name: str) -> dict[str, Any]:
    return yaml.safe_load((robust_demo / ".github/workflows" / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(argnames="robust_demo__is_setup", argvalues=[False], indirect=True, ids=["no-setup"])
class TestWorkflow:
    @pytest.mark.parametrize(argnames="robust_demo__add_rust_extension", argvalues=[False], indirect=True, ids=["base"])
    @pytest.mark.parametrize(
        argnames="robust_file__path__relative",
        argvalues=templates_matching(".github/workflows/*[!rust].yml"),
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
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_release_check_is_read_only(robust_demo: Path) -> None:
    workflow = _workflow(robust_demo, "release-check.yml")

    assert workflow["permissions"] == {"contents": "read"}


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_release_check_builds_only_release_pull_requests(robust_demo: Path) -> None:
    workflow = _workflow(robust_demo, "release-check.yml")

    assert workflow["jobs"]["build"]["if"] == "startsWith(github.head_ref, 'release/')"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_release_check_delegates_immutable_build(robust_demo: Path) -> None:
    build = _workflow(robust_demo, "release-check.yml")["jobs"]["build"]

    assert (build["uses"], build["with"]) == (
        "./.github/workflows/release-build.yml",
        {
            "ref": "${{ github.event.pull_request.head.sha }}",
            "artifact-prefix": "release-check",
        },
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_finalize_release_orders_tag_validation_build_and_publication(robust_demo: Path) -> None:
    jobs = _workflow(robust_demo, "finalize-release.yml")["jobs"]

    assert {
        "build": jobs["build"]["needs"],
        "bundle": jobs["bundle"]["needs"],
        "pypi": jobs["pypi"]["needs"],
        "github-release": jobs["github-release"]["needs"],
    } == {
        "build": "validate",
        "bundle": "build",
        "pypi": ["bundle"],
        "github-release": "pypi",
    }


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_finalize_release_pypi_environment_and_permissions(robust_demo: Path) -> None:
    job = _workflow(robust_demo, "finalize-release.yml")["jobs"]["pypi"]

    assert (job["environment"], job["permissions"]) == (
        "pypi",
        {"contents": "read", "id-token": "write"},
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
def test_finalize_release_optional_crates_job(
    robust_demo: Path,
    robust_demo__publish_rust_package: bool,
) -> None:
    jobs = _workflow(robust_demo, "finalize-release.yml")["jobs"]

    assert ("crates-io" in jobs) is robust_demo__publish_rust_package


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_finalize_release_orders_crates_before_pypi(robust_demo: Path) -> None:
    jobs = _workflow(robust_demo, "finalize-release.yml")["jobs"]

    assert (jobs["crates-io"]["needs"], jobs["pypi"]["needs"]) == (
        ["validate", "bundle"],
        ["bundle", "crates-io"],
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_finalize_release_delegates_crates_publication_to_local_interface(robust_demo: Path) -> None:
    job = _workflow(robust_demo, "finalize-release.yml")["jobs"]["crates-io"]

    assert job["steps"][-1]["run"] == "uv run --locked nox -s publish-rust"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_finalize_release_uses_ephemeral_github_token(robust_demo: Path) -> None:
    job = _workflow(robust_demo, "finalize-release.yml")["jobs"]["github-release"]

    assert job["steps"][-1]["env"] == {"GH_TOKEN": "${{ github.token }}"}


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_finalize_release_has_no_pat_or_app_credentials(robust_demo: Path) -> None:
    workflow_text = json.dumps(_workflow(robust_demo, "finalize-release.yml")).upper()

    assert all(marker not in workflow_text for marker in ("PERSONAL_ACCESS_TOKEN", "APP_PRIVATE_KEY", "APP_ID"))


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_finalize_release_is_tag_triggered(robust_demo: Path) -> None:
    workflow = cast("dict[object, object]", _workflow(robust_demo, "finalize-release.yml"))
    triggers = workflow.get("on", workflow.get(True))

    assert triggers == {"push": {"tags": ["v*"]}}


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_finalize_release_fetches_main_tag_ancestry(robust_demo: Path) -> None:
    validate = _workflow(robust_demo, "finalize-release.yml")["jobs"]["validate"]
    checkout = validate["steps"][0]
    fetch = next(step for step in validate["steps"] if step["name"] == "Fetch main release ancestry")

    assert (checkout["with"]["fetch-depth"], fetch["run"]) == (
        0,
        "git fetch origin main:refs/remotes/origin/main --tags",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_release_build_workflow_accepts_python_requests(robust_demo: Path) -> None:
    workflow_text = (robust_demo / ".github/workflows/release-build.yml").read_text(encoding="utf-8")
    release_commands = [line.strip() for line in workflow_text.splitlines() if "build-release" in line]

    assert (
        any("--python" in command for command in release_commands),
        all("--interpreter" not in command for command in release_commands),
    ) == (True, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_finalize_release_drops_automatic_tag_testpypi_and_backmerge(robust_demo: Path) -> None:
    jobs = _workflow(robust_demo, "finalize-release.yml")["jobs"]

    assert set(jobs).isdisjoint({"tag", "testpypi", "backmerge", "resolve"})


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize("old_workflow", ["prepare-release.yml", "release-python.yml"])
def test_old_release_workflows_are_removed(robust_demo: Path, old_workflow: str) -> None:
    assert not (robust_demo / ".github/workflows" / old_workflow).exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_release_build_uses_supported_runner_labels(robust_demo: Path) -> None:
    matrix = _workflow(robust_demo, "release-build.yml")["jobs"]["build"]["strategy"]["matrix"]["include"]

    assert {entry["runner"] for entry in matrix} <= _SUPPORTED_GITHUB_RUNNERS


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("workflow_name", ["release-check.yml", "release-build.yml", "finalize-release.yml"])
def test_maturin_release_workflows_establish_rust(robust_demo: Path, workflow_name: str) -> None:
    workflow_text = (robust_demo / ".github/workflows" / workflow_name).read_text(encoding="utf-8")

    assert "dtolnay/rust-toolchain@stable" in workflow_text


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_crates_publication_establishes_rust(robust_demo: Path) -> None:
    job = _workflow(robust_demo, "finalize-release.yml")["jobs"]["crates-io"]

    assert any(step.get("uses") == "dtolnay/rust-toolchain@stable" for step in job["steps"])


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_build_rust_workflow_builds_only_core_for_target(robust_demo: Path) -> None:
    workflow = _workflow(robust_demo, "build-rust.yml")
    steps = cast("list[dict[str, object]]", workflow["jobs"]["build-rust"]["steps"])
    build_step = next(
        step
        for step in steps
        if isinstance(step.get("run"), str) and str(step["run"]).strip().startswith("cargo build")
    )
    run_command = build_step.get("run")
    assert isinstance(run_command, str)
    command = " ".join(run_command.split())

    assert (
        "--manifest-path rust/core/Cargo.toml" in command,
        "--locked" in command,
        "--target ${{ matrix.platform.target }}" in command,
        "cd rust" not in command,
    ) == (True, True, True, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_test_workflow_runs_declared_msrv(robust_demo: Path) -> None:
    workflow = _workflow(robust_demo, "test-rust.yml")
    job = workflow["jobs"]["test-rust-msrv"]

    assert (job["name"], job["runs-on"], job["steps"][-1]["run"]) == (
        "Test Rust MSRV 1.83",
        "ubuntu-latest",
        "uvx nox -s tests-rust-msrv",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("workflow_name", ["build-rust.yml", "test-rust.yml", "lint-rust.yml"])
def test_rust_workflow_path_filters_cover_workspace_inputs(robust_demo: Path, workflow_name: str) -> None:
    workflow = cast("dict[object, object]", _workflow(robust_demo, workflow_name))
    triggers = cast("dict[str, dict[str, object]]", workflow.get("on", workflow.get(True)))
    expected_paths = {
        "rust/**/*.rs",
        "rust/**/Cargo.toml",
        "rust/Cargo.lock",
        "noxfile.py",
        f".github/workflows/{workflow_name}",
    }
    event_paths = {event: set(cast("list[str]", triggers[event]["paths"])) for event in ("pull_request", "push")}

    assert event_paths == {
        "pull_request": expected_paths,
        "push": expected_paths,
    }


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_build_rust_workflow_names_reusable_core_crate(robust_demo: Path) -> None:
    workflow = _workflow(robust_demo, "build-rust.yml")
    job = cast("dict[str, object]", workflow["jobs"]["build-rust"])
    steps = cast("list[dict[str, object]]", job["steps"])
    build_step = next(step for step in steps if step.get("run") is not None and "cargo build" in str(step["run"]))
    names = (workflow["name"], job["name"], build_step["name"])

    assert all("Rust" in str(name) and "Core" in str(name) and "Crates" not in str(name) for name in names)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_build_rust_workflow_does_not_setup_python(robust_demo: Path) -> None:
    workflow = _workflow(robust_demo, "build-rust.yml")
    steps = cast("list[dict[str, object]]", workflow["jobs"]["build-rust"]["steps"])
    actions = {str(step["uses"]).split("@", maxsplit=1)[0] for step in steps if isinstance(step.get("uses"), str)}

    assert actions.isdisjoint({"astral-sh/setup-uv", "actions/setup-python"})


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize(
    "workflow_name",
    [path.name for path in templates_matching(".github/workflows/*.yml")],
)
def test_generated_workflow_actions_use_version_references(robust_demo: Path, workflow_name: str) -> None:
    workflow = _workflow(robust_demo, workflow_name)
    references = [
        step["uses"].split(" #", maxsplit=1)[0]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if "uses" in step and not step["uses"].startswith("./")
    ]

    assert (bool(references), all(_VERSIONED_ACTION_REFERENCE.fullmatch(reference) for reference in references)) == (
        True,
        True,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("workflow_name", ["release-check.yml", "release-build.yml", "finalize-release.yml"])
def test_release_workflow_has_no_multiline_business_logic(robust_demo: Path, workflow_name: str) -> None:
    workflow = _workflow(robust_demo, workflow_name)
    run_commands = [step["run"] for job in workflow["jobs"].values() for step in job.get("steps", []) if "run" in step]

    assert all("\n" not in command for command in run_commands)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_finalize_release_uses_minimal_top_level_permissions(robust_demo: Path) -> None:
    workflow = _workflow(robust_demo, "finalize-release.yml")

    assert workflow["permissions"] == {"contents": "read"}
