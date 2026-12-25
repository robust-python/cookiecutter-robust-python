"""Assembly and SHA-256 verification of one complete Python release bundle."""

import hashlib
import shutil
from pathlib import Path

from .artifacts import normalize_distribution_name
from .artifacts import parse_distribution_filename
from .artifacts import semver_to_pep440
from .config import ReleaseConfiguration
from .errors import ArtifactError
from .git import verify_head_sha
from .metadata import commitizen_project_version
from .model import BundleRequest
from .process import CommandRunner


_SHA256_CHUNK_SIZE = 65536


def _require_single_file(directory: Path, *, expected_suffix: str, label: str) -> Path:
    """Require a directory to exist and contain exactly one file with the expected suffix."""
    try:
        resolved = directory.resolve()
        if not resolved.is_dir():
            raise ArtifactError(f"Expected {label} directory {resolved} does not exist.")
        entries = sorted(entry for entry in resolved.iterdir() if entry.name != ".gitignore")
    except (OSError, RuntimeError) as error:
        raise ArtifactError(f"Could not inspect {label} directory {directory}.") from error
    if len(entries) != 1 or not entries[0].is_file() or not entries[0].name.endswith(expected_suffix):
        raise ArtifactError(
            f"Expected exactly one {expected_suffix!r} file in {label} directory {resolved}, found {[e.name for e in entries]!r}."
        )
    return entries[0]


def _collect_expected_wheels(wheels_directory: Path, expected_cases: tuple[str, ...]) -> list[Path]:
    """Collect exactly one wheel per expected case and reject unexpected sibling entries."""
    try:
        resolved = wheels_directory.resolve()
        if not resolved.is_dir():
            raise ArtifactError(f"Expected wheels directory {resolved} does not exist.")
        actual_entries = sorted(entry for entry in resolved.iterdir() if entry.name != ".gitignore")
    except (OSError, RuntimeError) as error:
        raise ArtifactError(f"Could not inspect wheels directory {wheels_directory}.") from error

    expected_set = set(expected_cases)
    unexpected = [entry.name for entry in actual_entries if entry.name not in expected_set or not entry.is_dir()]
    if unexpected:
        raise ArtifactError(f"Unexpected entries in wheels directory {resolved}: {unexpected!r}.")

    return [
        _require_single_file(resolved / case_id, expected_suffix=".whl", label=f"wheel case {case_id!r}")
        for case_id in expected_cases
    ]


def _verify_identities(
    files: list[Path],
    *,
    expected_name: str,
    expected_version: str,
) -> None:
    """Verify unique filenames and matching project name and PEP 440 version."""
    seen_names: set[str] = set()
    for file_path in files:
        if file_path.name in seen_names:
            raise ArtifactError(f"Duplicate distribution filename {file_path.name!r} in release bundle.")
        seen_names.add(file_path.name)
        actual_name, actual_version = parse_distribution_filename(file_path)
        if actual_name != expected_name:
            raise ArtifactError(
                f"Distribution {file_path.name!r} has name {actual_name!r}, expected {expected_name!r}."
            )
        if actual_version != expected_version:
            raise ArtifactError(
                f"Distribution {file_path.name!r} has version {actual_version!r}, expected {expected_version!r}."
            )


def _sha256_file(path: Path) -> str:
    """Compute the lowercase hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(_SHA256_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _prepare_clean_bundle_root(output_directory: Path) -> tuple[Path, Path]:
    """Require an empty target bundle directory so stale artifacts cannot leak."""
    try:
        bundle_root = output_directory.resolve()
        python_dir = bundle_root / "python"
        checksums_file = bundle_root / "SHA256SUMS"
        if (python_dir.exists() and any(python_dir.iterdir())) or checksums_file.exists():
            raise ArtifactError(f"Bundle output directory {bundle_root} already contains release bundle files.")
        python_dir.mkdir(parents=True, exist_ok=True)
    except (OSError, RuntimeError) as error:
        raise ArtifactError(f"Could not prepare bundle output directory {output_directory}.") from error
    return bundle_root, python_dir


def assemble_bundle(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    request: BundleRequest,
) -> Path:
    """Validate completeness, metadata, and hashes across all Python release artifacts."""
    request.validate()
    if request.expected_sha is not None:
        verify_head_sha(runner, request.expected_sha)

    project_version = commitizen_project_version(runner)
    expected_name = normalize_distribution_name(configuration.project_name)
    expected_pep440 = semver_to_pep440(project_version)

    sdist = _require_single_file(request.sdist_directory, expected_suffix=".tar.gz", label="sdist")
    wheels = _collect_expected_wheels(request.wheels_directory, request.expected_cases)
    collected = sorted([sdist, *wheels], key=lambda item: item.name)
    _verify_identities(collected, expected_name=expected_name, expected_version=expected_pep440)
    runner.run_dev_tool("twine", "check", "--strict", *collected)

    bundle_root, python_dir = _prepare_clean_bundle_root(request.output_directory)
    checksum_lines: list[str] = []
    try:
        for source_file in collected:
            destination = python_dir / source_file.name
            _ = shutil.copy2(source_file, destination)
            checksum_lines.append(f"{_sha256_file(destination)}  python/{destination.name}")
        (bundle_root / "SHA256SUMS").write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")
    except OSError as error:
        raise ArtifactError(f"Could not write release bundle to {bundle_root}.") from error
    return bundle_root
