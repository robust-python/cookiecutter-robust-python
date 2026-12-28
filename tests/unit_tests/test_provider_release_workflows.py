import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.util import normalize_ci_session_name
from tests.util import registered_nox_sessions


_NOX_SESSION_PATTERN = re.compile(r"\bnox\s+-s\s+[\"']?([a-zA-Z0-9_.\-${}]+)[\"']?")


def _provider_pipeline(robust_demo: Path, provider: str) -> dict[str, Any]:
    relative_path = {
        "gitlab": ".gitlab-ci.yml",
        "bitbucket": "bitbucket-pipelines.yml",
    }[provider]
    return yaml.safe_load((robust_demo / relative_path).read_text(encoding="utf-8"))


def _gitlab_include(robust_demo: Path, name: str) -> dict[str, Any]:
    return yaml.safe_load((robust_demo / ".gitlab/ci" / name).read_text(encoding="utf-8"))


def _parallel_step_counts(node: object) -> list[int]:
    counts: list[int] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "parallel":
                if isinstance(value, list):
                    counts.append(len(value))
                elif isinstance(value, dict) and isinstance(value.get("steps"), list):
                    counts.append(len(value["steps"]))
            counts.extend(_parallel_step_counts(value))
    elif isinstance(node, list):
        for item in node:
            counts.extend(_parallel_step_counts(item))
    return counts


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_python_abi", ["abi3", "cpython"], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab", "bitbucket"], indirect=True)
def test_provider_pipeline_renders_and_invokes_only_registered_nox_sessions(
    robust_demo: Path,
    robust_demo__repository_provider: str,
) -> None:
    assert _provider_pipeline(robust_demo, robust_demo__repository_provider)
    registered = registered_nox_sessions(robust_demo)
    files = (
        [robust_demo / ".gitlab-ci.yml", *sorted((robust_demo / ".gitlab/ci").glob("*.yml"))]
        if robust_demo__repository_provider == "gitlab"
        else [robust_demo / "bitbucket-pipelines.yml"]
    )
    invoked: set[str] = set()
    for config_file in files:
        active_lines = [
            line for line in config_file.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")
        ]
        for match in _NOX_SESSION_PATTERN.finditer("\n".join(active_lines)):
            invoked.add(normalize_ci_session_name(match.group(1)))

    assert invoked
    assert invoked <= registered


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
def test_gitlab_uses_modular_includes_and_automates_tag_publication_without_bypass(
    robust_demo: Path,
    robust_demo__add_rust_extension: bool,
    robust_demo__publish_rust_package: bool,
) -> None:
    root = _provider_pipeline(robust_demo, "gitlab")
    includes = [entry["local"] for entry in root["include"]]
    publish = _gitlab_include(robust_demo, "release-publish.yml")
    check = _gitlab_include(robust_demo, "release-check.yml")
    publish_text = (robust_demo / ".gitlab/ci/release-publish.yml").read_text(encoding="utf-8")

    assert ".gitlab/ci/release-publish.yml" in includes
    assert (".gitlab/ci/build-rust.yml" in includes) is robust_demo__add_rust_extension
    assert "GITLAB_RELEASE_ENABLED" not in publish_text
    tag_check_commands = "\n".join(check["release-check-tag"]["script"])
    assert "nox -s release-check -- --tag" in tag_check_commands
    assert "--expected-sha" not in tag_check_commands
    assert (
        publish["publish-python"]["id_tokens"],
        "--trusted-publishing automatic" in publish["publish-python"]["script"][0],
        "publish-rust" in publish,
        publish["release-page"]["image"],
        publish["release-page"]["release"]["description"],
        "assets" in publish["release-page"]["release"],
        "release-page-rc" in publish,
        "assets" not in publish["release-page-rc"]["release"],
    ) == (
        {"PYPI_ID_TOKEN": {"aud": "pypi"}},
        True,
        robust_demo__add_rust_extension and robust_demo__publish_rust_package,
        "registry.gitlab.com/gitlab-org/cli:latest",
        "./release-notes.md",
        True,
        True,
        True,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["gitlab"], indirect=True)
def test_gitlab_defaults_to_free_tier_runners_and_keeps_macos_commented(robust_demo: Path) -> None:
    runners = _gitlab_include(robust_demo, "runners.yml")
    test_python = _gitlab_include(robust_demo, "test-python.yml")
    build_rust = _gitlab_include(robust_demo, "build-rust.yml")
    release_build = _gitlab_include(robust_demo, "release-build.yml")
    release_publish = _gitlab_include(robust_demo, "release-publish.yml")
    windows_setup = "\n".join(runners[".windows-x64"]["before_script"])
    test_python_raw = (robust_demo / ".gitlab/ci/test-python.yml").read_text(encoding="utf-8")
    release_build_raw = (robust_demo / ".gitlab/ci/release-build.yml").read_text(encoding="utf-8")

    assert "test-python-macos" not in test_python
    assert "coverage" in test_python
    assert set(build_rust) == {"build-rust-linux-x64", "build-rust-linux-arm64", "build-rust-windows"}
    assert "build-python-wheel-macos-arm64" not in release_build
    assert "build-python-wheel-macos-x64" not in release_build
    assert (
        runners[".linux-x64"]["image"].endswith("-bookworm"),
        runners[".linux-arm64"]["image"].endswith("-bookworm"),
        ".uv-cache-windows-x64" in runners[".windows-x64"]["extends"],
        "$env:TEMP" in windows_setup,
        "Invoke-RestMethod" in windows_setup,
        "export " not in windows_setup,
        "${PYTHON_VERSION//.}" not in test_python_raw,
        "${PYTHON_VERSION//.}" not in release_build_raw,
        release_publish["publish-python"]["resource_group"] != release_publish["publish-rust"]["resource_group"],
    ) == (True, True, True, True, True, True, True, True, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_python_abi", ["abi3", "cpython"], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["bitbucket"], indirect=True)
def test_bitbucket_automates_stable_tags_skips_rc_publication_and_covers_hotfix(
    robust_demo: Path,
    robust_demo__add_rust_extension: bool,
    robust_demo__publish_rust_package: bool,
) -> None:
    pipeline = _provider_pipeline(robust_demo, "bitbucket")
    tags = pipeline["pipelines"]["tags"]
    rc_serialized = json.dumps(tags["v*-rc*"])
    stable_serialized = json.dumps(tags["v*"])
    prs = pipeline["pipelines"]["pull-requests"]
    parallel_counts = _parallel_step_counts(pipeline["pipelines"])

    assert pipeline["image"].endswith("-bookworm")
    assert all(count >= 2 for count in parallel_counts)
    assert list(tags) == ["v*-rc*", "v*"]
    assert (
        "release-check -- --tag" in rc_serialized,
        "release-bundle" in rc_serialized,
        "publish-python" in rc_serialized,
        "publish-rust" in rc_serialized,
    ) == (
        True,
        True,
        False,
        False,
    )
    assert (
        "release-check -- --tag" in stable_serialized,
        "release-bundle" in stable_serialized,
        "publish-python" in stable_serialized,
        "publish-rust" in stable_serialized,
        '"deployment": "pypi"' in stable_serialized,
        '"deployment": "crates-io"' in stable_serialized,
        "release/*" in prs,
        "hotfix/*" in prs,
        "coverage" in json.dumps(prs["**"]),
    ) == (
        True,
        True,
        True,
        robust_demo__add_rust_extension and robust_demo__publish_rust_package,
        True,
        robust_demo__add_rust_extension and robust_demo__publish_rust_package,
        True,
        True,
        True,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__repository_provider", ["bitbucket"], indirect=True)
def test_bitbucket_defaults_to_free_linux_x64_with_no_self_hosted_active_steps(robust_demo: Path) -> None:
    pipeline = _provider_pipeline(robust_demo, "bitbucket")
    serialized = json.dumps(pipeline)

    assert "self.hosted" not in serialized
    assert "x86_64-unknown-linux-gnu" in serialized
    assert "aarch64-unknown-linux-musl" in serialized
    assert "x86_64-pc-windows-msvc" not in serialized
