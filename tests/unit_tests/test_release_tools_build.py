from collections.abc import Callable
from pathlib import Path

import pytest

from tests.plugins.release_tools import ArtifactBuildingRunner
from tests.plugins.release_tools import RecordingRunner
from tests.plugins.release_tools import RenderedReleaseTools
from tests.plugins.release_tools import SymlinkLoopPath


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    ("has_rust_extension", "target", "python_request", "smoke_pythons"),
    [
        (False, "x86_64-unknown-linux-gnu", None, ()),
        (True, None, None, ()),
        (False, None, "", ()),
        (False, None, "3.13", ("",)),
    ],
    ids=["pure-target", "maturin-no-target", "empty-python", "empty-smoke-python"],
)
def test_wheel_request_rejects_inconsistent_arguments(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
    has_rust_extension: bool,
    target: str | None,
    python_request: str | None,
    smoke_pythons: tuple[str, ...],
) -> None:
    request = release_tools.model.WheelBuildRequest(
        output_directory=tmp_path,
        target=release_tools.model.ReleaseTarget.parse_optional(target),
        python_request=python_request,
        smoke_pythons=smoke_pythons,
    )

    with pytest.raises(release_tools.errors.InvalidArgumentsError):
        request.validate_for_project(has_rust_extension=has_rust_extension)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_sdist_request_rejects_empty_smoke_python(release_tools: RenderedReleaseTools, tmp_path: Path) -> None:
    request = release_tools.model.SdistBuildRequest(output_directory=tmp_path, smoke_python="")

    with pytest.raises(release_tools.errors.InvalidArgumentsError):
        request.validate()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize(
    ("target", "uses_manylinux"),
    [
        ("x86_64-unknown-linux-gnu", True),
        ("aarch64-unknown-linux-gnu", True),
        ("x86_64-apple-darwin", False),
        ("aarch64-apple-darwin", False),
        ("x86_64-pc-windows-msvc", False),
    ],
)
def test__build_maturin_wheel_plans_supported_target(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
    target: str,
    uses_manylinux: bool,
) -> None:
    runner = RecordingRunner()
    request = release_tools.model.WheelBuildRequest(
        output_directory=tmp_path,
        target=release_tools.model.ReleaseTarget.parse_optional(target),
        python_request="3.13",
    )

    release_tools.build._build_maturin_wheel(runner, request, tmp_path, "python-executable")

    assert runner.calls == [
        (
            "uv",
            "run",
            "--locked",
            "--only-group",
            "dev",
            "maturin",
            "build",
            "--locked",
            "--release",
            "--out",
            tmp_path,
            "--target",
            target,
            *(("--zig", "--manylinux", "2014") if uses_manylinux else ()),
            "--interpreter",
            "python-executable",
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_build_sdist_pure_python_builds_and_smoke_tests_on_min_python(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    output = tmp_path / "dist" / "sdist"
    runner = ArtifactBuildingRunner()

    sdist = release_tools.build.build_sdist(
        runner,
        release_configuration_factory(tmp_path, min_python="3.11", max_python="3.14"),
        release_tools.model.SdistBuildRequest(output_directory=output),
    )

    smoke_venvs = [call[4] for call in runner.calls if call[:2] == ("uv", "venv")]
    assert (sdist.name, smoke_venvs) == ("example-1.2.3.tar.gz", ["3.11"])
    assert runner.calls[0] == ("uv", "build", "--sdist", "--out-dir", output.resolve())


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_build_sdist_maturin_invokes_locked_maturin(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    output = tmp_path / "dist" / "sdist"
    runner = ArtifactBuildingRunner()

    sdist = release_tools.build.build_sdist(
        runner,
        release_configuration_factory(tmp_path, has_rust_extension=True),
        release_tools.model.SdistBuildRequest(output_directory=output),
    )

    assert sdist.name == "example-1.2.3.tar.gz"
    assert runner.calls[0] == (
        "uv",
        "run",
        "--locked",
        "--only-group",
        "dev",
        "maturin",
        "sdist",
        "--out",
        output.resolve(),
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize(
    ("min_python", "max_python", "rust_python_abi", "expected_smoke"),
    [
        ("3.10", "3.14", "abi3", ["3.10", "3.14"]),
        ("3.13", "3.13", "abi3", ["3.13"]),
        ("3.10", "3.14", "cpython", ["3.12"]),
    ],
    ids=["abi3-range", "abi3-single", "cpython"],
)
def test_build_wheel_runs_expected_smoke_interpreters(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
    min_python: str,
    max_python: str,
    rust_python_abi: str,
    expected_smoke: list[str],
) -> None:
    output = tmp_path / "dist" / "wheels" / "cell"
    runner = ArtifactBuildingRunner(
        ["python-executable"],
        wheel_abi="abi3" if rust_python_abi == "abi3" else "cp312",
        wheel_python_tag="cp310" if rust_python_abi == "abi3" else "cp312",
    )
    config = release_configuration_factory(
        tmp_path,
        min_python=min_python,
        max_python=max_python,
        has_rust_extension=True,
        rust_python_abi=rust_python_abi,
    )
    request = release_tools.model.WheelBuildRequest(
        output_directory=output,
        target=release_tools.model.ReleaseTarget.WINDOWS_X86_64,
        python_request="3.12" if rust_python_abi == "cpython" else min_python,
    )

    _ = release_tools.build.build_wheel(runner, config, request)

    smoked_pythons = [call[4] for call in runner.calls if call[:2] == ("uv", "venv")]
    assert smoked_pythons == expected_smoke


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_build_wheel_rejects_mismatched_abi_or_platform_tag(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    output = tmp_path / "dist" / "wheels" / "bad"
    runner = ArtifactBuildingRunner(["python-executable"], wheel_abi="cp312", wheel_python_tag="cp312")
    config = release_configuration_factory(tmp_path, has_rust_extension=True, rust_python_abi="abi3")
    request = release_tools.model.WheelBuildRequest(
        output_directory=output,
        target=release_tools.model.ReleaseTarget.LINUX_X86_64,
        python_request="3.10",
    )

    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.build.build_wheel(runner, config, request)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_build_wheel_rejects_preexisting_distribution_artifacts(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    output = tmp_path / "dist"
    output.mkdir()
    (output / "existing-1.2.3-py3-none-any.whl").write_bytes(b"existing")
    runner = RecordingRunner()

    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.build.build_wheel(
            runner,
            release_configuration_factory(tmp_path),
            release_tools.model.WheelBuildRequest(output_directory=output, target=None, python_request="3.14"),
        )

    assert runner.calls == []


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_build_wheel_translates_output_resolution_failure(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.build.build_wheel(
            RecordingRunner(),
            release_configuration_factory(tmp_path),
            release_tools.model.WheelBuildRequest(
                output_directory=SymlinkLoopPath("looped-dist"),
                target=None,
                python_request="3.14",
            ),
        )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_build_python_distributions_validates_wheel_request_before_building_sdist(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    sdist_dir = tmp_path / "dist" / "sdist"
    wheel_dir = tmp_path / "dist" / "wheels"
    runner = ArtifactBuildingRunner()

    with pytest.raises(release_tools.errors.InvalidArgumentsError):
        _ = release_tools.build.build_python_distributions(
            runner,
            release_configuration_factory(tmp_path, has_rust_extension=False),
            sdist_request=release_tools.model.SdistBuildRequest(output_directory=sdist_dir),
            wheel_request=release_tools.model.WheelBuildRequest(
                output_directory=wheel_dir,
                target=release_tools.model.ReleaseTarget.LINUX_X86_64,
                python_request=None,
            ),
        )

    assert runner.calls == []
    assert not sdist_dir.exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_build_python_distributions_rejects_shared_output_dir_before_building(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    shared_dir = tmp_path / "dist"
    runner = ArtifactBuildingRunner()

    with pytest.raises(release_tools.errors.InvalidArgumentsError, match="distinct"):
        _ = release_tools.build.build_python_distributions(
            runner,
            release_configuration_factory(tmp_path, has_rust_extension=False),
            sdist_request=release_tools.model.SdistBuildRequest(output_directory=shared_dir),
            wheel_request=release_tools.model.WheelBuildRequest(
                output_directory=shared_dir,
                target=None,
                python_request=None,
            ),
        )

    assert runner.calls == []


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_build_python_distributions_rejects_prepopulated_wheel_dir_before_building_sdist(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    sdist_dir = tmp_path / "dist" / "sdist"
    wheel_dir = tmp_path / "dist" / "wheels"
    wheel_dir.mkdir(parents=True)
    _ = (wheel_dir / "existing-1.2.3-py3-none-any.whl").write_bytes(b"stale")
    runner = ArtifactBuildingRunner()

    with pytest.raises(release_tools.errors.ArtifactError):
        _ = release_tools.build.build_python_distributions(
            runner,
            release_configuration_factory(tmp_path, has_rust_extension=False),
            sdist_request=release_tools.model.SdistBuildRequest(output_directory=sdist_dir),
            wheel_request=release_tools.model.WheelBuildRequest(
                output_directory=wheel_dir,
                target=None,
                python_request=None,
            ),
        )

    assert runner.calls == []
    assert not sdist_dir.exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_build_python_distributions_builds_sdist_and_wheel(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
    robust_demo__add_rust_extension: bool,
) -> None:
    sdist_dir = tmp_path / "dist" / "sdist"
    wheel_dir = tmp_path / "dist" / "wheels"
    runner = ArtifactBuildingRunner(["python-executable"])
    config = release_configuration_factory(tmp_path, has_rust_extension=robust_demo__add_rust_extension)
    target = release_tools.model.ReleaseTarget.WINDOWS_X86_64 if robust_demo__add_rust_extension else None

    sdist, wheel = release_tools.build.build_python_distributions(
        runner,
        config,
        sdist_request=release_tools.model.SdistBuildRequest(output_directory=sdist_dir),
        wheel_request=release_tools.model.WheelBuildRequest(
            output_directory=wheel_dir,
            target=target,
            python_request=None,
        ),
    )

    assert sdist.parent == sdist_dir.resolve()
    assert wheel.parent == wheel_dir.resolve()
