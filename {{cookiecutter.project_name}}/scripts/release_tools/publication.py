"""Registry publication of validated release artifacts."""

from pathlib import Path

from .artifacts import is_python_distribution
from .config import ReleaseConfiguration
from .errors import PublicationError
from .model import TrustedPublishing
from .process import CommandRunner


def publish_python(
    runner: CommandRunner,
    artifacts: tuple[Path, ...],
    *,
    repository_url: str | None,
    trusted_publishing: TrustedPublishing,
) -> None:
    """Publish explicitly selected and validated Python distributions."""
    if not artifacts:
        raise PublicationError("At least one Python release artifact is required for publication.")
    if repository_url == "":
        raise PublicationError("The publication repository URL must not be empty when provided.")
    try:
        resolved_artifacts = tuple(sorted({artifact.resolve() for artifact in artifacts}))
        invalid_artifacts = tuple(
            artifact
            for artifact in resolved_artifacts
            if not artifact.is_file() or not is_python_distribution(artifact)
        )
    except (OSError, RuntimeError) as error:
        raise PublicationError("Could not inspect the selected Python release artifacts.") from error
    if invalid_artifacts:
        raise PublicationError(f"Invalid Python release artifacts: {list(invalid_artifacts)!r}.")
    runner.run("uv", "run", "--locked", "twine", "check", "--strict", *resolved_artifacts)
    upload_arguments = ["--trusted-publishing", trusted_publishing.value]
    if repository_url is not None:
        upload_arguments.extend(("--publish-url", repository_url))
    runner.run("uv", "publish", *upload_arguments, *resolved_artifacts)


def publish_rust(runner: CommandRunner, configuration: ReleaseConfiguration) -> None:
    """Publish exactly the configured Rust core with environment credentials."""
    if not configuration.publishes_rust_package:
        raise PublicationError("This project is not configured to publish its Rust core crate.")
    runner.run(
        "cargo",
        "publish",
        "--locked",
        "--manifest-path",
        configuration.rust_core_manifest,
    )
