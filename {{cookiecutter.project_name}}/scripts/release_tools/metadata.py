"""Release metadata validation and release-note extraction."""

import json
from pathlib import Path
from typing import cast

from .config import ReleaseConfiguration
from .errors import ReleaseMetadataError
from .process import CommandRunner
from .rust import check_rust_semver


def commitizen_project_version(runner: CommandRunner) -> str:
    """Read the authoritative project version through Commitizen's provider."""
    return runner.require_output("uv", "run", "--locked", "cz", "version", "--project")


def validate_changelog(changelog: Path, version: str) -> None:
    """Require exactly one Commitizen changelog heading for a version."""
    if not changelog.is_file():
        raise ReleaseMetadataError("CHANGELOG.md does not exist; run prepare-release first.")
    heading_prefix = f"## v{version} ("
    try:
        changelog_lines = changelog.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        raise ReleaseMetadataError(f"Could not read changelog {changelog}.") from error
    matching_headings = [line for line in changelog_lines if line.startswith(heading_prefix)]
    if len(matching_headings) != 1:
        raise ReleaseMetadataError(f"CHANGELOG.md must contain exactly one {heading_prefix!r} heading.")


def validate_cargo_workspace_versions(metadata_text: str, expected_version: str) -> None:
    """Require every Cargo workspace package to use the Commitizen version."""
    try:
        metadata_object = cast("object", json.loads(metadata_text))
    except json.JSONDecodeError as error:
        raise ReleaseMetadataError("Cargo returned invalid JSON workspace metadata.") from error
    if not isinstance(metadata_object, dict):
        raise ReleaseMetadataError("Cargo workspace metadata must be a JSON object.")
    metadata = cast("dict[object, object]", metadata_object)
    packages_object = metadata.get("packages")
    if not isinstance(packages_object, list):
        raise ReleaseMetadataError("Cargo workspace metadata does not contain a package list.")

    versions: set[str] = set()
    for package_object in cast("list[object]", packages_object):
        if not isinstance(package_object, dict):
            raise ReleaseMetadataError("Cargo workspace metadata contains a package without a valid version.")
        package = cast("dict[object, object]", package_object)
        version_object = package.get("version")
        if not isinstance(version_object, str):
            raise ReleaseMetadataError("Cargo workspace metadata contains a package without a valid version.")
        versions.add(version_object)
    if versions != {expected_version}:
        raise ReleaseMetadataError(
            f"Cargo workspace versions {sorted(versions)!r} do not match Commitizen {expected_version}."
        )


def prepare_release(runner: CommandRunner, configuration: ReleaseConfiguration, requested_version: str) -> None:
    """Have Commitizen update release metadata without committing or tagging."""
    bump_arguments = (
        ("--increment", requested_version.upper())
        if requested_version.upper() in {"MAJOR", "MINOR", "PATCH"}
        else (requested_version,)
    )
    runner.run(
        "uv",
        "run",
        "--locked",
        "cz",
        "bump",
        *bump_arguments,
        "--version-files-only",
        "--changelog",
        "--check-consistency",
        "--yes",
    )
    if configuration.has_rust_extension:
        refresh_and_check_cargo_lock(runner, configuration)


def refresh_and_check_cargo_lock(runner: CommandRunner, configuration: ReleaseConfiguration) -> None:
    """Refresh the Cargo lock after Commitizen's version edit and check the workspace."""
    runner.run("cargo", "check", "--workspace", "--manifest-path", configuration.rust_workspace_manifest)


def validate_release(runner: CommandRunner, configuration: ReleaseConfiguration) -> None:
    """Validate version, changelog, locks, and package publication inputs."""
    project_version = commitizen_project_version(runner)
    validate_changelog(configuration.changelog, project_version)
    runner.run("uv", "lock", "--check")
    if not configuration.has_rust_extension:
        return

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
    runner.run("cargo", "package", "--locked", "--manifest-path", configuration.rust_core_manifest)
    if not configuration.publishes_rust_package:
        return

    runner.run(
        "cargo",
        "publish",
        "--dry-run",
        "--locked",
        "--manifest-path",
        configuration.rust_core_manifest,
    )
    check_rust_semver(runner, configuration)


def write_release_notes(
    runner: CommandRunner,
    requested_version: str,
    output_path: Path,
) -> None:
    """Write Commitizen's release notes for the authoritative version."""
    version = requested_version.removeprefix("v")
    project_version = commitizen_project_version(runner)
    if version != project_version:
        raise ReleaseMetadataError(f"Requested notes for {version}, but Commitizen reports {project_version}.")
    notes = runner.require_output("uv", "run", "--locked", "cz", "changelog", version, "--dry-run")
    try:
        destination = output_path.resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(notes.rstrip() + "\n", encoding="utf-8")
    except (OSError, RuntimeError, UnicodeError) as error:
        raise ReleaseMetadataError(f"Could not write release notes to {output_path}.") from error
