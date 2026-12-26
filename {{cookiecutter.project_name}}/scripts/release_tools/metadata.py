"""Release version resolution, preparation, metadata validation, and release notes."""

import json
from pathlib import Path
from typing import cast

from .config import ReleaseConfiguration
from .errors import InvalidArgumentsError
from .errors import ReleaseMetadataError
from .git import verify_head_sha
from .model import is_valid_release_version
from .process import CommandRunner


_INCREMENT_KEYWORDS = {"MAJOR", "MINOR", "PATCH"}


def commitizen_project_version(runner: CommandRunner) -> str:
    """Read the authoritative project version through Commitizen's provider."""
    return runner.require_dev_tool_output("cz", "version", "--project")


def resolve_next_version(
    runner: CommandRunner,
    requested_version: str | None = None,
    *,
    prerelease: str | None = None,
) -> str:
    """Resolve one SemVer2 release version once for all preparation steps."""
    if prerelease is not None and prerelease != "rc":
        raise InvalidArgumentsError(f"Unsupported prerelease phase {prerelease!r}; only 'rc' is supported.")
    if requested_version is not None:
        normalized = requested_version.strip()
        if not normalized:
            raise InvalidArgumentsError("Requested release version or increment must not be empty.")
        if normalized.upper() not in _INCREMENT_KEYWORDS:
            candidate = normalized.removeprefix("v")
            if prerelease is not None:
                raise InvalidArgumentsError("Do not combine an explicit version with --prerelease.")
            if not is_valid_release_version(candidate):
                raise InvalidArgumentsError(
                    f"Version {normalized!r} must be MAJOR, MINOR, PATCH, or SemVer2 (X.Y.Z or X.Y.Z-rc.N)."
                )
            return candidate
        bump_arguments: list[str] = ["--increment", normalized.upper()]
    else:
        bump_arguments = []

    if prerelease is not None:
        bump_arguments.extend(("--prerelease", prerelease))

    resolved = runner.require_dev_tool_output("cz", "bump", "--get-next", "--yes", *bump_arguments)
    candidate = resolved.splitlines()[-1].strip().removeprefix("v")
    if not is_valid_release_version(candidate):
        raise ReleaseMetadataError(f"Commitizen returned unsupported next version {candidate!r}.")
    return candidate


def prepare_python_release(runner: CommandRunner, version: str) -> None:
    """Update Commitizen-managed version files, uv.lock, and CHANGELOG.md for one explicit version."""
    normalized = version.strip().removeprefix("v")
    if not is_valid_release_version(normalized):
        raise InvalidArgumentsError(f"Release preparation requires a valid SemVer2 version, got {version!r}.")
    runner.run_dev_tool(
        "cz",
        "bump",
        normalized,
        "--version-files-only",
        "--changelog",
        "--check-consistency",
        "--yes",
    )


def extract_changelog_section(changelog: Path, version: str) -> str:
    """Extract the single Commitizen-generated section for a version from CHANGELOG.md."""
    if not changelog.is_file():
        raise ReleaseMetadataError("CHANGELOG.md does not exist; run release-prepare first.")
    heading_prefix = f"## v{version} ("
    try:
        changelog_lines = changelog.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        raise ReleaseMetadataError(f"Could not read changelog {changelog}.") from error
    matching_indices = [index for index, line in enumerate(changelog_lines) if line.startswith(heading_prefix)]
    if len(matching_indices) != 1:
        raise ReleaseMetadataError(f"CHANGELOG.md must contain exactly one {heading_prefix!r} heading.")
    start_index = matching_indices[0]
    end_index = next(
        (index for index in range(start_index + 1, len(changelog_lines)) if changelog_lines[index].startswith("## ")),
        len(changelog_lines),
    )
    section = "\n".join(changelog_lines[start_index:end_index]).strip()
    if not section:
        raise ReleaseMetadataError(f"CHANGELOG.md section for {heading_prefix!r} is empty.")
    return section


def validate_changelog(changelog: Path, version: str) -> None:
    """Require exactly one Commitizen changelog heading for a version."""
    _ = extract_changelog_section(changelog, version)


def _extract_cargo_versions(metadata_object: object) -> set[str]:
    """Extract unique package versions from parsed cargo metadata JSON."""
    if not isinstance(metadata_object, dict):
        raise ReleaseMetadataError("Cargo workspace metadata must be a JSON object.")
    packages_object = cast("dict[object, object]", metadata_object).get("packages")
    if not isinstance(packages_object, list):
        raise ReleaseMetadataError("Cargo workspace metadata does not contain a package list.")
    versions: set[str] = set()
    for package_object in cast("list[object]", packages_object):
        if not isinstance(package_object, dict):
            raise ReleaseMetadataError("Cargo workspace metadata contains a package without a valid version.")
        version_object = cast("dict[object, object]", package_object).get("version")
        if not isinstance(version_object, str):
            raise ReleaseMetadataError("Cargo workspace metadata contains a package without a valid version.")
        versions.add(version_object)
    return versions


def validate_cargo_workspace_versions(metadata_text: str, expected_version: str) -> None:
    """Require every Cargo workspace package to use the Commitizen version."""
    try:
        metadata_object = cast("object", json.loads(metadata_text))
    except json.JSONDecodeError as error:
        raise ReleaseMetadataError("Cargo returned invalid JSON workspace metadata.") from error
    versions = _extract_cargo_versions(metadata_object)
    if versions != {expected_version}:
        raise ReleaseMetadataError(
            f"Cargo workspace versions {sorted(versions)!r} do not match Commitizen {expected_version}."
        )


def check_release(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    *,
    expected_sha: str | None = None,
) -> str:
    """Validate version, changelog, and committed lockfiles for the current checkout."""
    if expected_sha is not None:
        verify_head_sha(runner, expected_sha)
    project_version = commitizen_project_version(runner)
    if not is_valid_release_version(project_version):
        raise ReleaseMetadataError(f"Commitizen version {project_version!r} is not a valid release version.")
    validate_changelog(configuration.changelog, project_version)
    runner.run("uv", "lock", "--check")
    if configuration.has_rust_extension:
        cargo_metadata = runner.require_output(
            "cargo",
            "metadata",
            "--locked",
            "--no-deps",
            "--format-version",
            "1",
            "--manifest-path",
            configuration.rust_workspace_manifest,
        )
        validate_cargo_workspace_versions(cargo_metadata, project_version)
    return project_version


def write_release_notes(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    requested_version: str | None,
    output_path: Path,
) -> Path:
    """Write the single validated changelog section for a prepared or tagged version."""
    project_version = commitizen_project_version(runner)
    version = (requested_version or project_version).strip().removeprefix("v")
    if not version:
        raise InvalidArgumentsError("Requested release-notes version must not be empty.")
    if version != project_version:
        raise ReleaseMetadataError(f"Requested notes for {version}, but Commitizen reports {project_version}.")
    notes = extract_changelog_section(configuration.changelog, version)
    try:
        destination = output_path.resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(notes.rstrip() + "\n", encoding="utf-8")
    except (OSError, RuntimeError, UnicodeError) as error:
        raise ReleaseMetadataError(f"Could not write release notes to {output_path}.") from error
    return destination
