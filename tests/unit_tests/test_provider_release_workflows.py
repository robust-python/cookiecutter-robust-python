import json
from pathlib import Path
from typing import Any

import pytest
import yaml


def _provider_pipeline(robust_demo: Path, provider: str) -> dict[str, Any]:
    relative_path = {
        "gitlab": ".gitlab-ci.yml",
        "bitbucket": "bitbucket-pipelines.yml",
    }[provider]
    return yaml.safe_load((robust_demo / relative_path).read_text(encoding="utf-8"))


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab", "bitbucket"], indirect=True)
def test_provider_pipeline_renders_for_python_and_maturin(
    robust_demo: Path,
    robust_demo__repository_provider: str,
) -> None:
    assert _provider_pipeline(robust_demo, robust_demo__repository_provider)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
def test_gitlab_release_publication_is_opt_in(robust_demo: Path) -> None:
    pipeline = _provider_pipeline(robust_demo, "gitlab")

    assert all(
        '$GITLAB_RELEASE_ENABLED == "true"' in job["rules"][0]["if"]
        for job in (
            pipeline["release-publish-python"],
            pipeline["release-notes"],
            pipeline["release-page"],
        )
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_gitlab_does_not_fake_crates_oidc_exchange(robust_demo: Path) -> None:
    pipeline = _provider_pipeline(robust_demo, "gitlab")
    pipeline_text = (robust_demo / ".gitlab-ci.yml").read_text(encoding="utf-8")

    assert (
        "CARGO_REGISTRY_TOKEN" not in pipeline_text,
        "publish-rust" not in pipeline_text,
        set(pipeline).isdisjoint({"release-publish-python", "release-page"}),
    ) == (True, True, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_gitlab_pypi_uses_supported_oidc_variable(robust_demo: Path) -> None:
    pipeline = _provider_pipeline(robust_demo, "gitlab")

    job = pipeline["release-publish-python"]

    assert (
        job["id_tokens"],
        "--trusted-publishing always" in job["script"][0],
    ) == ({"PYPI_ID_TOKEN": {"aud": "pypi"}}, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_gitlab_release_uses_supported_cli_with_commitizen_notes(robust_demo: Path) -> None:
    pipeline = _provider_pipeline(robust_demo, "gitlab")

    assert (
        pipeline["release-notes"]["needs"],
        pipeline["release-page"]["image"],
        pipeline["release-page"]["needs"],
        pipeline["release-page"]["release"]["description"],
    ) == (
        ["release-publish-python"],
        "registry.gitlab.com/gitlab-org/cli:latest",
        [{"job": "release-notes", "artifacts": True}],
        "./release-notes.md",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["bitbucket"], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_bitbucket_tag_pipeline_validates_and_builds_without_publishing(robust_demo: Path) -> None:
    pipeline = _provider_pipeline(robust_demo, "bitbucket")
    tag_steps = pipeline["pipelines"]["tags"]["v*"]
    serialized_steps = json.dumps(tag_steps)

    assert (
        "validate-release-tag" in serialized_steps,
        "build-release" in serialized_steps,
        "publish-python" in serialized_steps,
        "publish-rust" in serialized_steps,
    ) == (True, True, False, False)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["bitbucket"], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_bitbucket_pipeline_has_no_registry_credentials(robust_demo: Path) -> None:
    pipeline_text = (robust_demo / "bitbucket-pipelines.yml").read_text(encoding="utf-8").upper()

    assert all(
        marker not in pipeline_text
        for marker in (
            "PYPI_TOKEN",
            "TWINE_PASSWORD",
            "CARGO_REGISTRY_TOKEN",
            "OIDC: TRUE",
        )
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab", "bitbucket"], indirect=True)
def test_provider_release_builds_accept_python_requests(
    robust_demo: Path,
    robust_demo__repository_provider: str,
) -> None:
    pipeline_text = (
        robust_demo / (".gitlab-ci.yml" if robust_demo__repository_provider == "gitlab" else "bitbucket-pipelines.yml")
    ).read_text(encoding="utf-8")
    release_commands = [line.strip() for line in pipeline_text.splitlines() if "build-release" in line]

    assert (
        any("--python" in command for command in release_commands),
        all("--interpreter" not in command for command in release_commands),
    ) == (True, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
@pytest.mark.parametrize("job_name", ["release-build-linux-x86-64", "release-build-linux-arm64"])
def test_gitlab_linux_native_builds_use_rust_image(robust_demo: Path, job_name: str) -> None:
    pipeline = _provider_pipeline(robust_demo, "gitlab")

    assert pipeline[job_name]["image"] == "rust:latest"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
def test_gitlab_maturin_release_validation_establishes_rust(robust_demo: Path) -> None:
    job = _provider_pipeline(robust_demo, "gitlab")["release-validate"]

    assert job["image"] == "rust:latest"
    assert any("uv/install.sh" in command for command in job["before_script"])


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["bitbucket"], indirect=True)
def test_bitbucket_maturin_release_validation_establishes_rust(robust_demo: Path) -> None:
    release_step = _provider_pipeline(robust_demo, "bitbucket")["pipelines"]["tags"]["v*"][0]["step"]

    assert release_step["image"] == "rust:latest"
    assert any("uv/install.sh" in command for command in release_step["script"])


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["bitbucket"], indirect=True)
def test_bitbucket_maturin_release_request_validation_establishes_rust(robust_demo: Path) -> None:
    release_step = _provider_pipeline(robust_demo, "bitbucket")["pipelines"]["pull-requests"]["release/*"][0]["step"]

    assert release_step["image"] == "rust:latest"
    assert any("uv/install.sh" in command for command in release_step["script"])


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
@pytest.mark.parametrize("job_name", ["release-build-macos-arm64", "release-build-macos-x86-64"])
def test_gitlab_macos_native_builds_install_rust_explicitly(robust_demo: Path, job_name: str) -> None:
    pipeline = _provider_pipeline(robust_demo, "gitlab")

    assert "https://sh.rustup.rs" in pipeline[job_name]["before_script"][0]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
def test_gitlab_windows_native_build_uses_powershell_environment(robust_demo: Path) -> None:
    job = _provider_pipeline(robust_demo, "gitlab")["release-build-windows-x64"]
    setup = "\n".join(job["before_script"])
    command = job["script"][0]

    assert (
        "Invoke-WebRequest" in setup,
        "Invoke-RestMethod" in setup,
        "$env:PATH" in setup,
        "$env:PYTHON_VERSION" in command,
        "export " not in setup,
    ) == (True, True, True, True, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
def test_gitlab_tag_validation_fetches_full_main_history(robust_demo: Path) -> None:
    job = _provider_pipeline(robust_demo, "gitlab")["release-validate-tag"]

    assert (job["variables"], job["script"][0]) == (
        {"GIT_DEPTH": "0"},
        "git fetch origin main:refs/remotes/origin/main --tags",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["bitbucket"], indirect=True)
def test_bitbucket_tag_validation_fetches_main_ancestry(robust_demo: Path) -> None:
    step = _provider_pipeline(robust_demo, "bitbucket")["pipelines"]["tags"]["v*"][0]["step"]

    assert (step["clone"], step["script"][1]) == (
        {"depth": "full"},
        "git fetch origin main:refs/remotes/origin/main --tags",
    )
