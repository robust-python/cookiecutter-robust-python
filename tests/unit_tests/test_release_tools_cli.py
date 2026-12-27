import json
from collections.abc import Callable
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
    ("arguments", "expected_code"),
    [
        (["--help"], 0),
        (["build-wheel", "--target", "riscv64-unknown-linux-gnu"], 2),
        (["publish-python", "--index", "unknown", "a.whl"], 2),
    ],
)
def test_main_returns_expected_exit_codes_without_click_import(
    release_tools: RenderedReleaseTools,
    arguments: list[str],
    expected_code: int,
) -> None:
    assert release_tools.cli.main(arguments) == expected_code


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_release_tools_cli_does_not_import_click_directly(robust_demo: Path) -> None:
    cli_source = (robust_demo / "scripts" / "release_tools" / "cli.py").read_text(encoding="utf-8")

    assert "import click" not in cli_source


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


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_prepare_release_resolves_once_and_updates_configured_languages(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
    robust_demo__add_rust_extension: bool,
) -> None:
    if robust_demo__add_rust_extension:
        manifest = tmp_path / "rust" / "Cargo.toml"
        manifest.parent.mkdir(parents=True)
        _ = manifest.write_text('[workspace.package]\nversion = "0.0.0"\n', encoding="utf-8")
        runner = RecordingRunner(["1.4.0\n", json.dumps({"packages": [{"version": "1.4.0"}]})])
    else:
        runner = RecordingRunner(["1.4.0\n"])
    config = release_configuration_factory(tmp_path, has_rust_extension=robust_demo__add_rust_extension)

    resolved = release_tools.cli.prepare_release(runner, config, "minor", prerelease="rc")

    assert resolved == "1.4.0"
    assert runner.calls[0][-4:] == ("--increment", "MINOR", "--prerelease", "rc")
    assert "cz" in runner.calls[1]
    assert "1.4.0" in runner.calls[1]
    assert (
        any(call[:3] == ("cargo", "update", "--workspace") for call in runner.calls) is robust_demo__add_rust_extension
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_prepare_command_prints_resolved_version(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    received: list[tuple[str | None, str | None]] = []

    def record_prepare(
        _runner: object,
        _config: object,
        requested_version: str | None = None,
        *,
        prerelease: str | None = None,
    ) -> str:
        received.append((requested_version, prerelease))
        return "1.4.0-rc.1"

    monkeypatch.setattr(release_tools.cli, "_runner", RecordingRunner)
    monkeypatch.setattr(release_tools.cli, "prepare_release", record_prepare)

    exit_code = release_tools.cli.main(["prepare", "minor", "--prerelease", "rc"])

    assert (exit_code, received, capsys.readouterr().out.strip()) == (0, [("minor", "rc")], "1.4.0-rc.1")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_build_python_command_routes_default_requests(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    robust_demo__add_rust_extension: bool,
) -> None:
    captured: list[tuple[object, object]] = []

    def record_distributions(
        _runner: object,
        _config: object,
        *,
        sdist_request: object,
        wheel_request: object,
    ) -> tuple[Path, Path]:
        captured.append((sdist_request, wheel_request))
        return tmp_path / "pkg-1.0.0.tar.gz", tmp_path / "pkg-1.0.0-py3-none-any.whl"

    monkeypatch.setattr(release_tools.cli, "_runner", RecordingRunner)
    monkeypatch.setattr(release_tools.cli, "build_python_distributions", record_distributions)

    exit_code = release_tools.cli.main(["build-python"])

    assert exit_code == 0
    assert len(captured) == 1
    sdist_request, wheel_request = captured[0]
    expected_root = release_tools.config.CONFIGURATION.repository_root
    assert sdist_request == release_tools.model.SdistBuildRequest(output_directory=expected_root / "dist" / "sdist")
    assert getattr(wheel_request, "output_directory", None) == expected_root / "dist" / "wheels"
    assert (getattr(wheel_request, "target", None) is not None) is robust_demo__add_rust_extension


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_build_python_command_routes_explicit_options(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: list[tuple[object, object]] = []

    def record_distributions(
        _runner: object,
        _config: object,
        *,
        sdist_request: object,
        wheel_request: object,
    ) -> tuple[Path, Path]:
        captured.append((sdist_request, wheel_request))
        return tmp_path / "pkg-1.0.0.tar.gz", tmp_path / "pkg-1.0.0-py3-none-any.whl"

    monkeypatch.setattr(release_tools.cli, "_runner", RecordingRunner)
    monkeypatch.setattr(release_tools.cli, "build_python_distributions", record_distributions)
    sdist_dir = tmp_path / "custom-sdist"
    wheel_dir = tmp_path / "custom-wheels"

    exit_code = release_tools.cli.main(
        [
            "build-python",
            "--sdist-out-dir",
            str(sdist_dir),
            "--wheel-out-dir",
            str(wheel_dir),
            "--target",
            "aarch64-unknown-linux-gnu",
            "--python",
            "3.12",
            "--smoke-python",
            "3.12",
        ]
    )

    assert exit_code == 0
    assert captured == [
        (
            release_tools.model.SdistBuildRequest(output_directory=sdist_dir),
            release_tools.model.WheelBuildRequest(
                output_directory=wheel_dir,
                target=release_tools.model.ReleaseTarget.LINUX_AARCH64,
                python_request="3.12",
                smoke_pythons=("3.12",),
            ),
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    ("robust_demo__add_rust_extension", "robust_demo__publish_rust_package"),
    [(False, False), (True, False), (True, True)],
    indirect=True,
    ids=["pure-python", "maturin-private", "maturin-public"],
)
def test_publish_release_publishes_configured_registries(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
    robust_demo__add_rust_extension: bool,
    robust_demo__publish_rust_package: bool,
) -> None:
    artifact = tmp_path / "example-1.2.3-py3-none-any.whl"
    _ = artifact.write_bytes(b"wheel")
    config = release_configuration_factory(
        tmp_path,
        has_rust_extension=robust_demo__add_rust_extension,
        publishes_rust_package=robust_demo__publish_rust_package,
    )
    runner = (
        RecordingRunner(["v1.2.3\n", "tag", "1.2.3", ""])
        if robust_demo__publish_rust_package
        else RecordingRunner([""])
    )

    release_tools.cli.publish_release(runner, config, (artifact,))

    assert any(call[:2] == ("uv", "publish") for call in runner.calls)
    assert any(call[:2] == ("cargo", "publish") for call in runner.calls) is robust_demo__publish_rust_package


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_publish_release_validates_rust_tag_before_uploading_to_pypi(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    artifact = tmp_path / "example-1.2.3-py3-none-any.whl"
    _ = artifact.write_bytes(b"wheel")
    config = release_configuration_factory(tmp_path, has_rust_extension=True, publishes_rust_package=True)
    runner = RecordingRunner([""])

    with pytest.raises(release_tools.errors.PublicationError, match="annotated release tag"):
        release_tools.cli.publish_release(runner, config, (artifact,))

    assert not any(call[:2] == ("uv", "publish") for call in runner.calls)
    assert not any(call[:2] == ("cargo", "publish") for call in runner.calls)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize(
    ("extra_args", "expected_stderr"),
    [
        (["--index", "testpypi"], "TestPyPI rehearsals"),
        (["--publish-url", "https://example.invalid/"], "TestPyPI rehearsals"),
        (["--allow-prerelease"], "--allow-prerelease"),
    ],
    ids=["testpypi", "publish-url", "allow-prerelease"],
)
def test_release_publish_rejects_disallowed_options(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    extra_args: list[str],
    expected_stderr: str,
) -> None:
    artifact = tmp_path / "example-1.2.3-py3-none-any.whl"

    exit_code = release_tools.cli.main(["release-publish", *extra_args, str(artifact)])

    assert exit_code == 2
    assert expected_stderr in capsys.readouterr().err
