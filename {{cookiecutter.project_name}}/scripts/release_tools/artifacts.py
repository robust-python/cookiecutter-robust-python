"""Classification, naming, and validation of Python release artifacts."""

import re
from pathlib import Path

from .errors import ArtifactError
from .model import SEMVER_VERSION_PATTERN


_NORMALIZE_SEPARATOR = re.compile(r"[-_.]+")
_PRERELEASE_MARKER = re.compile(r"(?:a|b|rc|dev)\d+", re.IGNORECASE)
_WHEEL_NAME_PART_COUNTS = frozenset({5, 6})


def is_python_distribution(path: Path) -> bool:
    """Return whether a path has a supported Python distribution suffix."""
    return path.suffix == ".whl" or path.name.endswith(".tar.gz")


def normalize_distribution_name(name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    return _NORMALIZE_SEPARATOR.sub("-", name).lower()


def semver_to_pep440(version: str) -> str:
    """Convert supported SemVer2 release syntax into its normalized PEP 440 form."""
    match = SEMVER_VERSION_PATTERN.fullmatch(version)
    if match is None:
        raise ArtifactError(f"Unsupported release version {version!r} for Python distribution matching.")
    core = f"{match.group(1)}.{match.group(2)}.{match.group(3)}"
    rc_number = match.group(4)
    return f"{core}rc{rc_number}" if rc_number is not None else core


def is_prerelease_version(version: str) -> bool:
    """Return whether a SemVer2 or PEP 440 version string identifies a prerelease."""
    return "-rc." in version or _PRERELEASE_MARKER.search(version) is not None


def parse_wheel_tags(path: Path) -> tuple[str, str, str]:
    """Extract (python_tag, abi_tag, platform_tag) from a validated wheel filename."""
    name = path.name
    if not name.endswith(".whl"):
        raise ArtifactError(f"Release artifact {path} is not a wheel.")
    parts = name.removesuffix(".whl").split("-")
    if len(parts) not in _WHEEL_NAME_PART_COUNTS or any(not part for part in parts):
        raise ArtifactError(f"Wheel filename {name!r} does not follow the wheel naming specification.")
    return parts[-3], parts[-2], parts[-1]


def parse_distribution_filename(path: Path) -> tuple[str, str]:
    """Extract normalized distribution name and PEP 440 version from a wheel or sdist name."""
    name = path.name
    if name.endswith(".whl"):
        stem = name.removesuffix(".whl")
        parts = stem.split("-")
        if len(parts) not in _WHEEL_NAME_PART_COUNTS or any(not part for part in parts):
            raise ArtifactError(f"Wheel filename {name!r} does not follow the wheel naming specification.")
        return normalize_distribution_name(parts[0]), parts[1]
    if name.endswith(".tar.gz"):
        stem = name.removesuffix(".tar.gz")
        if "-" not in stem:
            raise ArtifactError(f"Source distribution filename {name!r} does not contain a version separator.")
        dist_name, version = stem.rsplit("-", maxsplit=1)
        if not dist_name or not version:
            raise ArtifactError(f"Source distribution filename {name!r} has an empty name or version.")
        return normalize_distribution_name(dist_name), version
    raise ArtifactError(f"Release artifact {path} is not a wheel or source distribution.")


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
