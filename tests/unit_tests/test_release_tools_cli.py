import json
from pathlib import Path

import pytest

from tests.plugins.release_tools import RecordingRunner
from tests.plugins.release_tools import RenderedReleaseTools


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_main_routes_typed_build_wheel_request(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    output = tmp_path / "release-dist"
    routed_requests: list[object] = []

    def record_build(_runner: object, _configuration: object, request: object) -> Path:
        routed_requests.append(request)
        return output / "example-1.2.3-cp312-cp312-manylinux_2_17_aarch64.whl"

    monkeypatch.setattr(release_tools.cli, "_runner", RecordingRunner)
    monkeypatch.setattr(release_tools.cli, "build_wheel", record_build)

    exit_code = release_tools.cli.main(
        [
            "build-wheel",
            "--out-dir",
            str(output),
            "--target",
            "aarch64-unknown-linux-gnu",
            "--python",
            "3.12",
        ]
    )

    assert exit_code == 0
    assert routed_requests == [
        release_tools.model.WheelBuildRequest(
            output_directory=output,
            target=release_tools.model.ReleaseTarget.LINUX_AARCH64,
            python_request="3.12",
            smoke_pythons=(),
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    "arguments",
    [
        ["build-wheel", "--target", "riscv64-unknown-linux-gnu"],
        ["publish-python", "--index", "unknown", "a.whl"],
    ],
)
def test_main_returns_exit_code_2_for_invalid_arguments(
    release_tools: RenderedReleaseTools,
    arguments: list[str],
) -> None:
    assert release_tools.cli.main(arguments) == 2


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
def test_cli_rust_commands_match_project_flags(
    release_tools: RenderedReleaseTools,
    robust_demo__add_rust_extension: bool,
    robust_demo__publish_rust_package: bool,
) -> None:
    command_names = {command.name for command in release_tools.cli.app.registered_commands}

    assert (
        {"prepare-rust", "package-rust"} <= command_names,
        {"publish-rust", "check-rust-semver"} <= command_names,
    ) == (
        robust_demo__add_rust_extension,
        robust_demo__add_rust_extension and robust_demo__publish_rust_package,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
def test_rendered_configuration_matches_project_release_policy(
    release_tools: RenderedReleaseTools,
    robust_demo__add_rust_extension: bool,
    robust_demo__publish_rust_package: bool,
) -> None:
    configuration = release_tools.config.CONFIGURATION

    assert (
        configuration.has_rust_extension,
        configuration.publishes_rust_package,
    ) == (
        robust_demo__add_rust_extension,
        robust_demo__add_rust_extension and robust_demo__publish_rust_package,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_publish_python_command_preserves_index_and_trusted_publishing_enums(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    artifact = tmp_path / "example-1.2.3-py3-none-any.whl"
    received: list[tuple[object, object]] = []

    def record_publication(
        _runner: object,
        _artifacts: object,
        *,
        index: object,
        repository_url: object,
        trusted_publishing: object,
        allow_prerelease: object,
    ) -> None:
        del repository_url, allow_prerelease
        received.append((index, trusted_publishing))

    monkeypatch.setattr(release_tools.cli, "_runner", RecordingRunner)
    monkeypatch.setattr(release_tools.cli, "publish_python", record_publication)

    exit_code = release_tools.cli.main(
        ["publish-python", "--index", "testpypi", "--trusted-publishing", "always", str(artifact)]
    )

    assert (exit_code, received) == (
        0,
        [(release_tools.model.PublishIndex.TESTPYPI, release_tools.model.TrustedPublishing.ALWAYS)],
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_rendered_pyright_configuration_includes_release_tools(robust_demo: Path) -> None:
    configuration = json.loads((robust_demo / "pyrightconfig.json").read_text(encoding="utf-8"))

    assert "scripts/release_tools" in configuration["include"]
