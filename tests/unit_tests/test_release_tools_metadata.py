from collections.abc import Callable
from pathlib import Path

import pytest

from tests.plugins.release_tools import RecordingRunner
from tests.plugins.release_tools import RenderedReleaseTools
from tests.plugins.release_tools import SymlinkLoopPath


def _write_changelog(repository: Path, version: str = "1.2.3") -> None:
    (repository / "CHANGELOG.md").write_text(f"## v{version} (2026-08-25)\n", encoding="utf-8")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_resolve_next_version_accepts_explicit_semver_without_calling_commitizen(
    release_tools: RenderedReleaseTools,
) -> None:
    runner = RecordingRunner()

    assert release_tools.metadata.resolve_next_version(runner, "v1.2.3-rc.1") == "1.2.3-rc.1"
    assert runner.calls == []


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_resolve_next_version_queries_commitizen_for_increment_and_prerelease(
    release_tools: RenderedReleaseTools,
) -> None:
    runner = RecordingRunner(["1.3.0-rc.0"])

    resolved = release_tools.metadata.resolve_next_version(runner, "minor", prerelease="rc")

    assert resolved == "1.3.0-rc.0"
    assert runner.calls == [
        (
            "uv",
            "run",
            "--locked",
            "--no-install-project",
            "--only-group",
            "dev",
            "cz",
            "bump",
            "--get-next",
            "--increment",
            "MINOR",
            "--prerelease",
            "rc",
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    ("requested", "prerelease"),
    [("1.2.3", "rc"), ("minor", "beta"), ("not-a-version", None), ("", None)],
)
def test_resolve_next_version_rejects_invalid_inputs(
    release_tools: RenderedReleaseTools,
    requested: str,
    prerelease: str | None,
) -> None:
    with pytest.raises(release_tools.errors.InvalidArgumentsError):
        release_tools.metadata.resolve_next_version(RecordingRunner(), requested, prerelease=prerelease)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_prepare_python_release_runs_exact_commitizen_command(release_tools: RenderedReleaseTools) -> None:
    runner = RecordingRunner()

    release_tools.metadata.prepare_python_release(runner, "v2.0.0")

    assert runner.calls == [
        (
            "uv",
            "run",
            "--locked",
            "--no-install-project",
            "--only-group",
            "dev",
            "cz",
            "bump",
            "2.0.0",
            "--version-files-only",
            "--changelog",
            "--check-consistency",
            "--yes",
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_prepare_rust_release_syncs_workspace_version_and_lock(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    assert release_tools.rust is not None
    manifest = tmp_path / "rust" / "Cargo.toml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        '[workspace]\nmembers = ["core", "python"]\n\n[workspace.package]\nversion = "0.0.0"\n', encoding="utf-8"
    )
    runner = RecordingRunner(['{"packages": [{"version": "1.2.3"}, {"version": "1.2.3"}]}'])

    release_tools.rust.prepare_rust_release(
        runner,
        release_configuration_factory(tmp_path, has_rust_extension=True),
        "1.2.3",
    )

    assert 'version = "1.2.3"' in manifest.read_text(encoding="utf-8")
    assert runner.calls[0] == ("cargo", "update", "--workspace", "--manifest-path", manifest)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_check_release_runs_pure_python_and_sha_validation(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    _write_changelog(tmp_path)
    runner = RecordingRunner(["abc123", "1.2.3"])

    version = release_tools.metadata.check_release(
        runner,
        release_configuration_factory(tmp_path),
        expected_sha="abc123",
    )

    assert version == "1.2.3"
    assert runner.calls == [
        ("git", "rev-parse", "HEAD"),
        ("uv", "run", "--locked", "--no-install-project", "--only-group", "dev", "cz", "version", "--project"),
        ("uv", "lock", "--check"),
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_check_release_validates_cargo_workspace_versions(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    _write_changelog(tmp_path)
    runner = RecordingRunner(["1.2.3", '{"packages": [{"version": "1.2.3"}, {"version": "1.2.3"}]}'])

    version = release_tools.metadata.check_release(
        runner,
        release_configuration_factory(tmp_path, has_rust_extension=True),
    )

    assert version == "1.2.3"
    assert runner.calls[-1] == (
        "cargo",
        "metadata",
        "--locked",
        "--no-deps",
        "--format-version",
        "1",
        "--manifest-path",
        tmp_path / "rust" / "Cargo.toml",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_write_release_notes_extracts_single_version_section_from_changelog(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    _ = (tmp_path / "CHANGELOG.md").write_text(
        "## v1.2.3 (2026-08-25)\n\n### Feat\n\n- current change\n\n## v1.2.2 (2026-08-01)\n\n### Fix\n\n- older change\n",
        encoding="utf-8",
    )
    output = tmp_path / "notes" / "release-notes.md"
    runner = RecordingRunner(["1.2.3"])

    _ = release_tools.metadata.write_release_notes(
        runner,
        release_configuration_factory(tmp_path),
        "v1.2.3",
        output,
    )

    assert output.read_text(encoding="utf-8") == "## v1.2.3 (2026-08-25)\n\n### Feat\n\n- current change\n"
    assert runner.calls == [
        ("uv", "run", "--locked", "--no-install-project", "--only-group", "dev", "cz", "version", "--project")
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_write_release_notes_translates_output_resolution_failure(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    _write_changelog(tmp_path, "1.2.3")
    with pytest.raises(release_tools.errors.ReleaseMetadataError):
        release_tools.metadata.write_release_notes(
            RecordingRunner(["1.2.3"]),
            release_configuration_factory(tmp_path),
            "1.2.3",
            SymlinkLoopPath("looped-notes.md"),
        )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("metadata", ["not-json", "[]", '{"packages": "not-a-list"}'])
def test_validate_cargo_workspace_versions_rejects_malformed_metadata(
    release_tools: RenderedReleaseTools,
    metadata: str,
) -> None:
    with pytest.raises(release_tools.errors.ReleaseMetadataError):
        release_tools.metadata.validate_cargo_workspace_versions(metadata, "1.2.3")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("heading_count", [0, 2])
def test_validate_changelog_requires_exactly_one_version_heading(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
    heading_count: int,
) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("\n".join(["## v1.2.3 (2026-08-25)"] * heading_count), encoding="utf-8")

    with pytest.raises(release_tools.errors.ReleaseMetadataError):
        release_tools.metadata.validate_changelog(changelog, "1.2.3")
