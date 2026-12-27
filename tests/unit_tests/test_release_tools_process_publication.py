import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.plugins.release_tools import RecordingRunner
from tests.plugins.release_tools import RenderedReleaseTools
from tests.plugins.release_tools import SymlinkLoopPath


class _UninspectablePath(type(Path())):
    def resolve(self, strict: bool = False) -> Path:
        del strict
        raise OSError("filesystem unavailable")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_run_does_not_disclose_trailing_arguments_on_failure(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
) -> None:
    credential_like_argument = "registry-token-value"
    runner = release_tools.process.CommandRunner(tmp_path)

    with pytest.raises(release_tools.errors.CommandExecutionError) as failure:
        runner.run(sys.executable, "-c", "raise SystemExit(7)", credential_like_argument)

    assert credential_like_argument not in str(failure.value)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_require_output_uses_explicit_executable(release_tools: RenderedReleaseTools, tmp_path: Path) -> None:
    runner = release_tools.process.CommandRunner(tmp_path)

    assert runner.require_output(sys.executable, "-c", "print('explicit-python')") == "explicit-python"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test__dev_tool_invocation_resolves_only_inside_active_venv_bin_dir(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "venv-bin"
    bin_dir.mkdir()
    cwd_dir = tmp_path / "cwd-decoy"
    cwd_dir.mkdir()
    suffix = ".cmd" if sys.platform == "win32" else ""
    tool_path = bin_dir / f"fake-tool{suffix}"
    decoy_path = cwd_dir / f"fake-tool{suffix}"
    missing_decoy = cwd_dir / f"missing-tool{suffix}"
    script_body = "@echo off\r\necho ok\r\n" if sys.platform == "win32" else "#!/bin/sh\necho ok\n"
    for path in (tool_path, decoy_path, missing_decoy):
        _ = path.write_text(script_body, encoding="utf-8")
        path.chmod(0o755)
    monkeypatch.chdir(cwd_dir)

    runner = release_tools.process.CommandRunner(cwd_dir, dev_tool_bin_dir=bin_dir)

    assert runner._dev_tool_invocation("fake-tool", ("--version",)) == (tool_path.absolute(), ("--version",))
    with pytest.raises(release_tools.errors.CommandExecutionError, match="missing-tool"):
        _ = runner._dev_tool_invocation("missing-tool", ("--version",))


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test__dev_tool_invocation_uses_uv_run_when_no_venv_bin_dir(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
) -> None:
    runner = release_tools.process.CommandRunner(tmp_path)

    assert runner._dev_tool_invocation("cz", ("version",)) == (
        "uv",
        ("run", "--locked", "--only-group", "dev", "cz", "version"),
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_require_dev_tool_output_executes_tool_from_venv_bin_dir(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
) -> None:
    bin_dir = tmp_path / "venv-bin"
    bin_dir.mkdir()
    tool_path = bin_dir / ("echo-tool.cmd" if sys.platform == "win32" else "echo-tool")
    script_body = (
        "@echo off\r\necho from-venv-bin\r\n" if sys.platform == "win32" else "#!/bin/sh\necho from-venv-bin\n"
    )
    _ = tool_path.write_text(script_body, encoding="utf-8")
    tool_path.chmod(0o755)
    runner = release_tools.process.CommandRunner(tmp_path, dev_tool_bin_dir=bin_dir)

    assert runner.require_dev_tool_output("echo-tool") == "from-venv-bin"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    ("in_venv", "has_executable", "expects_bin_dir"),
    [
        (True, True, True),
        (False, True, False),
        (True, False, False),
    ],
    ids=["active-venv", "system-python", "empty-executable"],
)
def test_for_current_environment_sets_dev_tool_bin_dir_only_in_valid_venv(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    in_venv: bool,
    has_executable: bool,
    expects_bin_dir: bool,
) -> None:
    base_dir = tmp_path / "base-python"
    venv_dir = tmp_path / "active-venv"
    executable_path = (venv_dir if in_venv else base_dir) / "bin" / "python"
    monkeypatch.setattr(sys, "prefix", str(venv_dir if in_venv else base_dir))
    monkeypatch.setattr(sys, "base_prefix", str(base_dir))
    monkeypatch.setattr(sys, "executable", str(executable_path) if has_executable else "")

    runner = release_tools.process.CommandRunner.for_current_environment(tmp_path)

    expected = executable_path.parent.absolute() if expects_bin_dir else None
    assert runner.dev_tool_bin_dir == expected


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_publish_python_uses_only_explicit_artifacts_for_pypi(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
) -> None:
    selected = tmp_path / "selected-1.2.3-py3-none-any.whl"
    selected.write_bytes(b"selected")
    (tmp_path / "stale-0.9.0.tar.gz").write_bytes(b"stale")
    runner = RecordingRunner([""])

    release_tools.publication.publish_python(
        runner,
        (selected,),
        index=release_tools.model.PublishIndex.PYPI,
        trusted_publishing=release_tools.model.TrustedPublishing.AUTOMATIC,
    )

    assert runner.calls[1:] == [
        (
            "uv",
            "run",
            "--locked",
            "--only-group",
            "dev",
            "twine",
            "check",
            "--strict",
            selected.resolve(),
        ),
        ("uv", "publish", "--trusted-publishing", "automatic", selected.resolve()),
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_publish_python_targets_testpypi_and_allows_rc_rehearsal(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
) -> None:
    artifact = tmp_path / "example-1.2.3rc1-py3-none-any.whl"
    artifact.write_bytes(b"wheel")
    runner = RecordingRunner()

    release_tools.publication.publish_python(
        runner,
        (artifact,),
        index=release_tools.model.PublishIndex.TESTPYPI,
        trusted_publishing=release_tools.model.TrustedPublishing.NEVER,
    )

    assert runner.calls[-1] == (
        "uv",
        "publish",
        "--trusted-publishing",
        "never",
        "--publish-url",
        "https://test.pypi.org/legacy/",
        artifact.resolve(),
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_publish_python_blocks_prerelease_on_pypi_unless_explicitly_allowed(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
) -> None:
    artifact = tmp_path / "example-1.2.3rc1-py3-none-any.whl"
    _ = artifact.write_bytes(b"wheel")
    runner = RecordingRunner([""])

    with pytest.raises(release_tools.errors.PublicationError):
        release_tools.publication.publish_python(runner, (artifact,))

    release_tools.publication.publish_python(runner, (artifact,), allow_prerelease=True)
    assert runner.calls[-1][0:2] == ("uv", "publish")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_publish_python_translates_malformed_wheel_filename_to_publication_error(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
) -> None:
    malformed = tmp_path / "not-a-valid-wheel.whl"
    _ = malformed.write_bytes(b"wheel")

    with pytest.raises(release_tools.errors.PublicationError):
        release_tools.publication.publish_python(RecordingRunner([""]), (malformed,))


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("bad_artifacts", [(), (_UninspectablePath("x.whl"),), (SymlinkLoopPath("x.whl"),)])
def test_publish_python_rejects_empty_or_uninspectable_artifacts(
    release_tools: RenderedReleaseTools,
    bad_artifacts: tuple[Path, ...],
) -> None:
    with pytest.raises(release_tools.errors.PublicationError):
        release_tools.publication.publish_python(RecordingRunner(), bad_artifacts)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_publish_rust_requires_stable_annotated_tag_and_publishes_core(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    assert release_tools.rust is not None
    config = release_configuration_factory(tmp_path, has_rust_extension=True, publishes_rust_package=True)
    runner = RecordingRunner(["v1.2.3\n", "tag", "1.2.3"])

    release_tools.rust.publish_rust(runner, config)

    assert runner.calls[-1] == (
        "cargo",
        "publish",
        "--locked",
        "--manifest-path",
        tmp_path / "rust" / "core" / "Cargo.toml",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_publish_rust_refuses_rc_tag_and_private_core(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    assert release_tools.rust is not None
    public_config = release_configuration_factory(tmp_path, has_rust_extension=True, publishes_rust_package=True)
    private_config = release_configuration_factory(tmp_path, has_rust_extension=True, publishes_rust_package=False)

    with pytest.raises(release_tools.errors.PublicationError):
        release_tools.rust.publish_rust(RecordingRunner(["v1.2.3-rc.1\n", "tag"]), public_config)

    with pytest.raises(release_tools.errors.PublicationError):
        release_tools.rust.publish_rust(RecordingRunner(["v1.2.3\n", "tag", "1.2.3"]), private_config)
