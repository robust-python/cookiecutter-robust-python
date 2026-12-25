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
            "--no-install-project",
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
