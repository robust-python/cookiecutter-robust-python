"""Consumer installation checks for Python release artifacts."""

import os
import tempfile
from pathlib import Path

from .artifacts import validated_distribution
from .config import ReleaseConfiguration
from .errors import ArtifactError
from .errors import InvalidArgumentsError
from .model import SmokeTestRequest
from .process import CommandRunner


def smoke_test_artifact(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    request: SmokeTestRequest,
) -> None:
    """Install one distribution with its dependencies and import its package."""
    artifact = _validated_smoke_request(request)
    _smoke_test_validated_artifact(runner, configuration, request, artifact)


def _validated_smoke_request(request: SmokeTestRequest) -> Path:
    """Validate the nonempty interpreter and artifact contract for direct callers."""
    if not request.python_request:
        raise InvalidArgumentsError("A nonempty Python request is required for a consumer smoke test.")
    if not request.artifact.name:
        raise ArtifactError("A release artifact path is required for a consumer smoke test.")
    return validated_distribution(request.artifact)


def _smoke_test_validated_artifact(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    request: SmokeTestRequest,
    artifact: Path,
) -> None:
    """Consumer-test an artifact after request validation."""
    try:
        with tempfile.TemporaryDirectory(prefix="release-smoke-") as temporary_directory:
            environment = Path(temporary_directory) / "environment"
            runner.run("uv", "venv", environment, "--python", request.python_request)
            runner.run("uv", "pip", "install", "--python", environment, artifact)
            python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            runner.run(python, "-c", f"import {configuration.package_name}")
    except OSError as error:
        raise ArtifactError("Could not create or clean the consumer smoke-test environment.") from error


def validate_sdist(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    request: SmokeTestRequest,
) -> None:
    """Validate and consumer-test one existing source distribution."""
    artifact = _validated_smoke_request(request)
    if not artifact.name.endswith(".tar.gz"):
        raise ArtifactError("Pass one .tar.gz source distribution and optional --python <request>.")
    _smoke_test_validated_artifact(runner, configuration, request, artifact)
