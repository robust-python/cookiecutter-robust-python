"""Registry publication of validated Python release distributions."""

from pathlib import Path

from .artifacts import is_prerelease_version
from .artifacts import is_python_distribution
from .artifacts import parse_distribution_filename
from .errors import ArtifactError
from .errors import PublicationError
from .git import head_release_tag
from .model import PublishIndex
from .model import TrustedPublishing
from .process import CommandRunner


def _resolve_distributions(artifacts: tuple[Path, ...]) -> tuple[Path, ...]:
    """Resolve and validate every explicitly provided distribution path."""
    if not artifacts:
        raise PublicationError("At least one Python release artifact is required for publication.")
    try:
        resolved = tuple(sorted({artifact.resolve() for artifact in artifacts}))
        invalid = tuple(
            artifact for artifact in resolved if not artifact.is_file() or not is_python_distribution(artifact)
        )
    except (OSError, RuntimeError) as error:
        raise PublicationError("Could not inspect the selected Python release artifacts.") from error
    if invalid:
        raise PublicationError(f"Invalid Python release artifacts: {list(invalid)!r}.")
    return resolved


def _guard_prerelease_upload(
    runner: CommandRunner,
    artifacts: tuple[Path, ...],
    *,
    index: PublishIndex,
    allow_prerelease: bool,
) -> None:
    """Refuse accidental prerelease uploads to production PyPI unless explicitly opted in."""
    if allow_prerelease or index is PublishIndex.TESTPYPI:
        return
    tag = head_release_tag(runner)
    if tag is not None and tag.is_prerelease:
        raise PublicationError(
            f"Refusing to publish release candidate tag {tag.raw!r} to PyPI. Pass --allow-prerelease to override."
        )
    for artifact in artifacts:
        try:
            _, version = parse_distribution_filename(artifact)
        except ArtifactError as error:
            raise PublicationError(str(error)) from error
        if is_prerelease_version(version):
            raise PublicationError(
                f"Refusing to publish prerelease artifact {artifact.name!r} to PyPI. Pass --allow-prerelease to override."
            )


def publish_python(
    runner: CommandRunner,
    artifacts: tuple[Path, ...],
    *,
    index: PublishIndex = PublishIndex.PYPI,
    repository_url: str | None = None,
    trusted_publishing: TrustedPublishing = TrustedPublishing.AUTOMATIC,
    allow_prerelease: bool = False,
) -> None:
    """Publish explicitly selected and validated Python distributions."""
    if repository_url == "":
        raise PublicationError("The publication repository URL must not be empty when provided.")
    resolved = _resolve_distributions(artifacts)
    _guard_prerelease_upload(runner, resolved, index=index, allow_prerelease=allow_prerelease)
    runner.run_dev_tool("twine", "check", "--strict", *resolved)

    upload_arguments: list[str] = ["--trusted-publishing", trusted_publishing.value]
    target_url = repository_url if repository_url is not None else index.publish_url
    if target_url is not None:
        upload_arguments.extend(("--publish-url", target_url))
    runner.run("uv", "publish", *upload_arguments, *resolved)
