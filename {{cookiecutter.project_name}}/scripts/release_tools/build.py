"""Construction and immediate consumer verification of Python release artifacts."""

from pathlib import Path

from .artifacts import distribution_artifacts
from .artifacts import normalize_distribution_name
from .artifacts import parse_distribution_filename
from .artifacts import parse_wheel_tags
from .config import ReleaseConfiguration
from .errors import ArtifactError
from .errors import InvalidArgumentsError
from .model import ArtifactCheckRequest
from .model import ReleaseTarget
from .model import SdistBuildRequest
from .model import WheelBuildRequest
from .process import CommandRunner
from .smoke import check_artifact


_MANYLINUX_POLICY = "2014"


def resolve_python(runner: CommandRunner, request: str) -> str:
    """Resolve one concrete Python executable through uv."""
    return runner.require_output("uv", "python", "find", request)


def _ensure_empty_output_dir(path: Path) -> Path:
    """Require an output directory path not to already contain distribution artifacts."""
    try:
        output_directory = path.resolve()
        existing = distribution_artifacts(output_directory) if output_directory.exists() else ()
    except (OSError, RuntimeError) as error:
        raise ArtifactError(f"Could not inspect release output directory {path}.") from error
    if existing:
        raise ArtifactError(f"Release output directory {output_directory} already contains distribution artifacts.")
    return output_directory


def _prepare_empty_output_dir(path: Path) -> Path:
    """Require an output directory with no existing Python distribution files and create it."""
    output_directory = _ensure_empty_output_dir(path)
    try:
        output_directory.mkdir(parents=True, exist_ok=True)
    except (OSError, RuntimeError) as error:
        raise ArtifactError(f"Could not prepare release output directory {path}.") from error
    return output_directory


def _single_distribution(output_directory: Path, *, expected_suffix: str) -> Path:
    """Require exactly one built distribution matching the expected suffix."""
    artifacts = distribution_artifacts(output_directory)
    matching = tuple(path for path in artifacts if path.name.endswith(expected_suffix))
    if len(artifacts) != 1 or len(matching) != 1:
        raise ArtifactError(
            f"Expected exactly one {expected_suffix!r} artifact in {output_directory}, found {[p.name for p in artifacts]!r}."
        )
    return matching[0]


def _default_wheel_smoke_pythons(
    configuration: ReleaseConfiguration,
    build_python: str,
    requested: tuple[str, ...],
) -> tuple[str, ...]:
    """Select consumer interpreters for smoke-testing one freshly built wheel."""
    if requested:
        return requested
    if configuration.has_rust_extension and configuration.rust_python_abi == "abi3":
        return configuration.abi3_smoke_pythons
    return (build_python,)


def _validate_built_distribution_name(artifact: Path, configuration: ReleaseConfiguration) -> None:
    """Require a freshly built distribution filename to match the project name."""
    actual_name, _ = parse_distribution_filename(artifact)
    expected_name = normalize_distribution_name(configuration.project_name)
    if actual_name != expected_name:
        raise ArtifactError(
            f"Built distribution {artifact.name!r} has project name {actual_name!r}, expected {expected_name!r}."
        )


def _validate_built_wheel_tags(
    wheel: Path,
    configuration: ReleaseConfiguration,
    target: ReleaseTarget | None,
    build_python: str,
) -> None:
    """Verify wheel ABI and platform tags match the requested build configuration."""
    _validate_built_distribution_name(wheel, configuration)
    python_tag, abi_tag, platform_tag = parse_wheel_tags(wheel)
    if not configuration.has_rust_extension:
        if abi_tag != "none" or platform_tag != "any":
            raise ArtifactError(f"Pure-Python wheel {wheel.name!r} must use 'none-any' tags.")
        return
    if target is None:
        raise InvalidArgumentsError("Maturin wheel builds require an explicit supported --target.")
    if configuration.rust_python_abi == "abi3":
        if abi_tag != "abi3":
            raise ArtifactError(f"abi3 wheel {wheel.name!r} must carry the 'abi3' ABI tag, got {abi_tag!r}.")
    else:
        expected_cp = f"cp{build_python.replace('.', '')}"
        if python_tag != expected_cp or abi_tag != expected_cp:
            raise ArtifactError(
                f"CPython wheel {wheel.name!r} must carry {expected_cp!r} python/ABI tags, got {python_tag!r}/{abi_tag!r}."
            )
    if any(token not in platform_tag for token in target.expected_platform_tokens):
        raise ArtifactError(
            f"Wheel {wheel.name!r} platform tag {platform_tag!r} does not match target {target.value!r}."
        )


def build_sdist(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    request: SdistBuildRequest,
) -> Path:
    """Build and consumer-test one source distribution."""
    request.validate()
    output_directory = _prepare_empty_output_dir(request.output_directory)
    if configuration.has_rust_extension:
        runner.run_dev_tool("maturin", "sdist", "--out", output_directory)
    else:
        runner.run("uv", "build", "--sdist", "--out-dir", output_directory)
    sdist = _single_distribution(output_directory, expected_suffix=".tar.gz")
    _validate_built_distribution_name(sdist, configuration)
    smoke_python = request.smoke_python or configuration.min_python
    check_artifact(runner, configuration, ArtifactCheckRequest(sdist, smoke_python))
    return sdist


def _build_maturin_wheel(
    runner: CommandRunner,
    request: WheelBuildRequest,
    output_directory: Path,
    python_executable: str,
) -> None:
    """Invoke Maturin to build one native release wheel."""
    if request.target is None:
        raise InvalidArgumentsError("Maturin wheel builds require an explicit supported --target.")
    wheel_command: list[str | Path] = [
        "build",
        "--locked",
        "--release",
        "--out",
        output_directory,
        "--target",
        request.target.value,
    ]
    if request.target.uses_manylinux:
        wheel_command.extend(("--zig", "--manylinux", _MANYLINUX_POLICY))
    wheel_command.extend(("--interpreter", python_executable))
    runner.run_dev_tool("maturin", *wheel_command)


def build_wheel(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    request: WheelBuildRequest,
) -> Path:
    """Build and consumer-test one release wheel."""
    request.validate_for_project(has_rust_extension=configuration.has_rust_extension)
    output_directory = _prepare_empty_output_dir(request.output_directory)
    default_build_python = (
        configuration.min_python
        if configuration.has_rust_extension and configuration.rust_python_abi == "abi3"
        else configuration.max_python
    )
    build_python = request.python_request or default_build_python
    python_executable = resolve_python(runner, build_python)
    if configuration.has_rust_extension:
        _build_maturin_wheel(runner, request, output_directory, python_executable)
    else:
        runner.run("uv", "build", "--wheel", "--out-dir", output_directory, "--python", python_executable)
    wheel = _single_distribution(output_directory, expected_suffix=".whl")
    _validate_built_wheel_tags(wheel, configuration, request.target, build_python)
    for smoke_python in _default_wheel_smoke_pythons(configuration, build_python, request.smoke_pythons):
        check_artifact(runner, configuration, ArtifactCheckRequest(wheel, smoke_python))
    return wheel


def build_python_distributions(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    *,
    sdist_request: SdistBuildRequest,
    wheel_request: WheelBuildRequest,
) -> tuple[Path, Path]:
    """Validate both requests up front, then build and consumer-test sdist and wheel."""
    sdist_request.validate()
    wheel_request.validate_for_project(has_rust_extension=configuration.has_rust_extension)
    sdist_directory = _ensure_empty_output_dir(sdist_request.output_directory)
    wheel_directory = _ensure_empty_output_dir(wheel_request.output_directory)
    if sdist_directory == wheel_directory:
        raise InvalidArgumentsError("Source distribution and wheel output directories must be distinct.")
    sdist = build_sdist(runner, configuration, sdist_request)
    wheel = build_wheel(runner, configuration, wheel_request)
    return sdist, wheel
