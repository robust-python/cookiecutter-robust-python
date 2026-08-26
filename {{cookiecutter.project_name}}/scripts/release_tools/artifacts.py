"""Classification and validation of Python release artifacts."""

from pathlib import Path

from .errors import ArtifactError


def is_python_distribution(path: Path) -> bool:
    """Return whether a path has a supported Python distribution suffix."""
    return path.suffix == ".whl" or path.name.endswith(".tar.gz")


def distribution_artifacts(directory: Path) -> tuple[Path, ...]:
    """List Python distributions in deterministic order."""
    try:
        return tuple(sorted((*directory.glob("*.whl"), *directory.glob("*.tar.gz"))))
    except OSError as error:
        raise ArtifactError(f"Could not inspect release artifact directory {directory}.") from error


def validated_distribution(path: Path) -> Path:
    """Resolve a path and require an existing Python distribution."""
    try:
        artifact = path.resolve()
        is_file = artifact.is_file()
    except (OSError, RuntimeError) as error:
        raise ArtifactError(f"Could not inspect release artifact {path}.") from error
    if not is_file:
        raise ArtifactError(f"Release artifact {artifact} does not exist.")
    if not is_python_distribution(artifact):
        raise ArtifactError(f"Release artifact {artifact} is not a wheel or source distribution.")
    return artifact
