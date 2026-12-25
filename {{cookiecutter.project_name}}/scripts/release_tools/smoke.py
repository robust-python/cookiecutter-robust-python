"""Isolated consumer installation and import checks for Python release artifacts."""

import os
import tarfile
import tempfile
from pathlib import Path

from .artifacts import distribution_artifacts
from .artifacts import validated_distribution
from .config import ReleaseConfiguration
from .errors import ArtifactError
from .errors import InvalidArgumentsError
from .model import ArtifactCheckRequest
from .process import CommandRunner


def _validate_tar_member(member: tarfile.TarInfo, destination: Path) -> None:
    """Reject archive members that escape the target directory or use unsafe file types."""
    if member.isdev() or member.isfifo() or member.issym() or member.islnk():
        raise ArtifactError(f"Source distribution contains unsupported archive entry {member.name!r}.")
    member_path = Path(member.name)
    if member_path.is_absolute() or ".." in member_path.parts:
        raise ArtifactError(f"Source distribution contains unsafe archive path {member.name!r}.")
    resolved = (destination / member_path).resolve()
    try:
        resolved.relative_to(destination)
    except ValueError as error:
        raise ArtifactError(f"Source distribution entry {member.name!r} escapes extraction directory.") from error


def _extract_sdist_safely(archive: Path, destination: Path) -> Path:
    """Unpack a source distribution safely and return its single top-level directory."""
    resolved_destination = destination.resolve()
    try:
        with tarfile.open(archive, mode="r:gz") as tar:
            members = tar.getmembers()
            if not members:
                raise ArtifactError(f"Source distribution {archive} is empty.")
            for member in members:
                _validate_tar_member(member, resolved_destination)
            tar.extractall(path=resolved_destination, members=members, filter="data")
    except (tarfile.TarError, OSError, RuntimeError) as error:
        raise ArtifactError(f"Could not safely unpack source distribution {archive}.") from error
    top_level_dirs = sorted(entry for entry in resolved_destination.iterdir() if entry.is_dir())
    if len(top_level_dirs) != 1:
        raise ArtifactError(
            f"Source distribution {archive} must unpack to one top-level directory, found {len(top_level_dirs)}."
        )
    return top_level_dirs[0]


def _build_wheel_from_sdist(
    runner: CommandRunner,
    archive: Path,
    working_root: Path,
    python_request: str,
) -> Path:
    """Unpack an sdist and build one temporary wheel outside the release output directory."""
    source_dir = _extract_sdist_safely(archive, working_root / "unpacked")
    wheel_dir = working_root / "built-wheel"
    wheel_dir.mkdir(parents=True, exist_ok=True)
    runner.run(
        "uv",
        "build",
        "--wheel",
        "--python",
        python_request,
        "--out-dir",
        wheel_dir,
        source_dir,
        cwd=working_root,
    )
    wheels = tuple(path for path in distribution_artifacts(wheel_dir) if path.suffix == ".whl")
    if len(wheels) != 1:
        raise ArtifactError(f"Building wheel from sdist {archive} produced {len(wheels)} wheels; expected 1.")
    return wheels[0]


def _import_statement(configuration: ReleaseConfiguration) -> str:
    """Return the consumer import assertion for the generated package."""
    if configuration.has_rust_extension:
        return f"import {configuration.package_name}, {configuration.package_name}._native"
    return f"import {configuration.package_name}"


def check_artifact(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    request: ArtifactCheckRequest,
) -> None:
    """Validate and consumer-test one wheel or source distribution outside the checkout."""
    if not request.python_request.strip():
        raise InvalidArgumentsError("A nonempty Python request is required for a consumer smoke test.")
    if not request.artifact.name:
        raise ArtifactError("A release artifact path is required for a consumer smoke test.")
    artifact = validated_distribution(request.artifact)
    runner.run_dev_tool("twine", "check", "--strict", artifact)
    try:
        with tempfile.TemporaryDirectory(prefix="release-smoke-") as temporary_directory:
            working_root = Path(temporary_directory).resolve()
            install_target = (
                _build_wheel_from_sdist(runner, artifact, working_root, request.python_request)
                if artifact.name.endswith(".tar.gz")
                else artifact
            )
            environment = working_root / "environment"
            runner.run("uv", "venv", environment, "--python", request.python_request, cwd=working_root)
            runner.run("uv", "pip", "install", "--python", environment, install_target, cwd=working_root)
            python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            runner.run(python, "-c", _import_statement(configuration), cwd=working_root)
    except OSError as error:
        raise ArtifactError("Could not create or clean the consumer smoke-test environment.") from error
