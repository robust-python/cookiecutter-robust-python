"""Construction of Python release artifacts."""

from pathlib import Path

from .artifacts import distribution_artifacts
from .config import ReleaseConfiguration
from .errors import ArtifactError
from .errors import InvalidArgumentsError
from .model import BuildRequest
from .model import SmokeTestRequest
from .process import CommandRunner
from .smoke import smoke_test_artifact


_MANYLINUX_POLICY = "2014"


def resolve_python(runner: CommandRunner, request: str) -> str:
    """Resolve one concrete Python executable through uv."""
    return runner.require_output("uv", "python", "find", request)


def build_validate_and_smoke_release(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    request: BuildRequest,
) -> tuple[Path, ...]:
    """Compose artifact construction, metadata validation, and consumer smoke tests."""
    request.validate_for_project(has_rust_extension=configuration.has_rust_extension)
    try:
        output_directory = request.output_directory.resolve()
        existing_artifacts = distribution_artifacts(output_directory)
        if existing_artifacts:
            raise ArtifactError(f"Release output directory {output_directory} already contains distribution artifacts.")
        output_directory.mkdir(parents=True, exist_ok=True)
    except (OSError, RuntimeError) as error:
        raise ArtifactError(f"Could not prepare release output directory {request.output_directory}.") from error

    python_executable = None
    if request.kind.includes_wheel:
        python_executable = resolve_python(runner, request.python_request or configuration.default_python)
    if configuration.has_rust_extension:
        _build_maturin(runner, request, output_directory, python_executable)
    else:
        _build_pure_python(runner, request, output_directory, python_executable)

    try:
        artifacts = distribution_artifacts(output_directory)
    except OSError as error:
        raise ArtifactError(f"Could not inspect release output directory {output_directory}.") from error
    if not artifacts:
        raise ArtifactError(f"No release artifacts were built in {output_directory}.")
    runner.run("uv", "run", "--locked", "twine", "check", "--strict", *artifacts)
    for artifact in artifacts:
        smoke_test_artifact(
            runner,
            configuration,
            SmokeTestRequest(artifact, python_executable or configuration.default_python),
        )
    return artifacts


def _build_maturin(
    runner: CommandRunner,
    request: BuildRequest,
    output_directory: Path,
    python_executable: str | None,
) -> None:
    """Build one validated Maturin release cell."""
    if request.kind.includes_wheel:
        if request.target is None:
            raise InvalidArgumentsError("Maturin wheel builds require an explicit supported --target.")
        wheel_command: list[str | Path] = [
            "uv",
            "run",
            "--locked",
            "maturin",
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
        if python_executable is not None:
            wheel_command.extend(("--interpreter", python_executable))
        runner.run(*wheel_command)
    if request.kind.includes_sdist:
        runner.run("uv", "run", "--locked", "maturin", "sdist", "--out", output_directory)


def _build_pure_python(
    runner: CommandRunner,
    request: BuildRequest,
    output_directory: Path,
    python_executable: str | None,
) -> None:
    """Build one validated pure-Python release cell."""
    if request.kind.includes_wheel:
        python_arguments = () if python_executable is None else ("--python", python_executable)
        runner.run("uv", "build", "--wheel", "--out-dir", output_directory, *python_arguments)
    if request.kind.includes_sdist:
        runner.run("uv", "build", "--sdist", "--out-dir", output_directory)
