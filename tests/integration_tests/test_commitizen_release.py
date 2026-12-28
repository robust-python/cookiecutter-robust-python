import importlib.util
import os
import shutil
import subprocess
from pathlib import Path
from typing import Protocol
from typing import cast

import pytest
import toml

from tests.constants import REPO_FOLDER


class _ExtractChangelog(Protocol):
    def __call__(self, changelog: Path, version: str) -> str: ...


def _load_extract_changelog(repository: Path) -> _ExtractChangelog:
    script = repository / "scripts" / "release.py"
    spec = importlib.util.spec_from_file_location("_rendered_release_script", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("_ExtractChangelog", module.extract_changelog_section)


def _run(command: list[str], repository: Path) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment.update(
        {
            "GIT_AUTHOR_NAME": "Release Test",
            "GIT_AUTHOR_EMAIL": "release-test@example.invalid",
            "GIT_COMMITTER_NAME": "Release Test",
            "GIT_COMMITTER_EMAIL": "release-test@example.invalid",
        }
    )
    return subprocess.run(  # noqa: S603
        command,
        cwd=repository,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )


def _bootstrap_offline_maturin_lock(repository: Path) -> None:
    pyproject = repository / "pyproject.toml"
    rendered_pyproject = pyproject.read_text(encoding="utf-8")
    pyproject.write_text(rendered_pyproject.replace("maturin[zig]", "maturin"), encoding="utf-8")
    _run(["uv", "lock", "--offline"], repository)
    pyproject.write_text(rendered_pyproject, encoding="utf-8")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_commitizen_version_files_only_release_round_trip(robust_demo: Path, tmp_path: Path) -> None:
    repository = tmp_path / "release-project"
    shutil.copytree(robust_demo, repository)
    _run(["uv", "lock", "--offline"], repository)
    _run(["git", "init", "--initial-branch", "main"], repository)
    _run(["git", "add", "."], repository)
    _run(["git", "commit", "-m", "chore: initialize project"], repository)
    feature = repository / "release-feature.txt"
    feature.write_text("release feature\n", encoding="utf-8")
    _run(["git", "add", "release-feature.txt"], repository)
    _run(["git", "commit", "-m", "feat: add release feature"], repository)

    _run(
        [
            "uv",
            "run",
            "--project",
            str(REPO_FOLDER),
            "--locked",
            "cz",
            "bump",
            "--increment",
            "PATCH",
            "--version-files-only",
            "--changelog",
            "--check-consistency",
            "--yes",
        ],
        repository,
    )
    _run(["git", "add", "pyproject.toml", "uv.lock", "CHANGELOG.md"], repository)
    _run(["git", "commit", "-m", "chore(release): v0.0.1"], repository)
    _run(["git", "tag", "--annotate", "v0.0.1", "--message", "v0.0.1"], repository)
    notes = _run(
        [
            "uv",
            "run",
            "--project",
            str(REPO_FOLDER),
            "--locked",
            "cz",
            "changelog",
            "0.0.1",
            "--dry-run",
        ],
        repository,
    )
    headings = [
        line
        for line in (repository / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("## v0.0.1 (")
    ]

    assert (len(headings), "## v0.0.1 (" in notes.stdout) == (1, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_commitizen_maturin_prerelease_round_trip(robust_demo: Path, tmp_path: Path) -> None:
    repository = tmp_path / "maturin-release-project"
    shutil.copytree(robust_demo, repository)
    _bootstrap_offline_maturin_lock(repository)
    _run(["cargo", "generate-lockfile", "--offline", "--manifest-path", "rust/Cargo.toml"], repository)
    _run(["git", "init", "--initial-branch", "main"], repository)
    _run(["git", "add", "."], repository)
    _run(["git", "commit", "-m", "chore: initialize maturin project"], repository)
    feature = repository / "release-feature.txt"
    feature.write_text("native release feature\n", encoding="utf-8")
    _run(["git", "add", "release-feature.txt"], repository)
    _run(["git", "commit", "-m", "feat: add native release feature"], repository)

    _run(
        [
            "uv",
            "run",
            "--project",
            str(REPO_FOLDER),
            "--locked",
            "cz",
            "bump",
            "0.1.0-rc.1",
            "--version-files-only",
            "--changelog",
            "--check-consistency",
            "--yes",
        ],
        repository,
    )
    _run(["cargo", "check", "--offline", "--workspace", "--manifest-path", "rust/Cargo.toml"], repository)
    _run(["git", "add", "pyproject.toml", "uv.lock", "rust/Cargo.toml", "rust/Cargo.lock", "CHANGELOG.md"], repository)
    _run(["git", "commit", "-m", "chore(release): v0.1.0-rc.1"], repository)
    _run(["git", "tag", "--annotate", "v0.1.0-rc.1", "--message", "v0.1.0-rc.1"], repository)
    commitizen_version = _run(
        ["uv", "run", "--project", str(REPO_FOLDER), "--locked", "cz", "version", "--project"],
        repository,
    ).stdout.strip()
    notes = _run(
        [
            "uv",
            "run",
            "--project",
            str(REPO_FOLDER),
            "--locked",
            "cz",
            "changelog",
            "0.1.0-rc.1",
            "--dry-run",
        ],
        repository,
    ).stdout
    pyproject_version = toml.load(repository / "pyproject.toml")["project"]["version"]
    uv_version = next(
        package["version"]
        for package in toml.load(repository / "uv.lock")["package"]
        if package["name"] == "robust-python-demo-maturin"
    )
    cargo_workspace_version = toml.load(repository / "rust/Cargo.toml")["workspace"]["package"]["version"]
    cargo_versions = {
        package["name"]: package["version"]
        for package in toml.load(repository / "rust/Cargo.lock")["package"]
        if package["name"].startswith("robust-python-demo-maturin")
    }
    changelog_headings = [
        line
        for line in (repository / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("## v0.1.0-rc.1 (")
    ]
    tag = _run(["git", "tag", "--points-at", "HEAD"], repository).stdout.strip()
    tag_type = _run(["git", "cat-file", "-t", "refs/tags/v0.1.0-rc.1"], repository).stdout.strip()

    assert (
        pyproject_version,
        uv_version,
        cargo_workspace_version,
        cargo_versions,
        len(changelog_headings),
        tag,
        tag_type,
        commitizen_version,
        "## v0.1.0-rc.1 (" in notes,
    ) == (
        "0.1.0-rc.1",
        "0.1.0-rc.1",
        "0.1.0-rc.1",
        {
            "robust-python-demo-maturin-core": "0.1.0-rc.1",
            "robust-python-demo-maturin-python": "0.1.0-rc.1",
        },
        1,
        "v0.1.0-rc.1",
        "tag",
        "0.1.0-rc.1",
        True,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_write_release_notes_succeeds_on_first_and_second_untagged_releases(
    robust_demo: Path,
    tmp_path: Path,
) -> None:
    repository = tmp_path / "untagged-notes-project"
    _ = shutil.copytree(robust_demo, repository)
    extract_changelog_section = _load_extract_changelog(repository)
    _ = _run(["uv", "lock", "--offline"], repository)
    _ = _run(["git", "init", "--initial-branch", "main"], repository)
    _ = _run(["git", "add", "."], repository)
    _ = _run(["git", "commit", "-m", "chore: initialize project"], repository)
    _ = (repository / "first.txt").write_text("first\n", encoding="utf-8")
    _ = _run(["git", "add", "first.txt"], repository)
    _ = _run(["git", "commit", "-m", "feat: first feature"], repository)
    _ = _run(
        [
            "uv",
            "run",
            "--project",
            str(REPO_FOLDER),
            "--locked",
            "cz",
            "bump",
            "0.1.0",
            "--version-files-only",
            "--changelog",
            "--check-consistency",
            "--yes",
        ],
        repository,
    )
    _ = _run(["git", "add", "pyproject.toml", "uv.lock", "CHANGELOG.md"], repository)
    _ = _run(["git", "commit", "-m", "chore(release): v0.1.0"], repository)

    first_section = extract_changelog_section(repository / "CHANGELOG.md", "0.1.0")
    assert "## v0.1.0 (" in first_section
    assert "first feature" in first_section

    _ = _run(["git", "tag", "--annotate", "v0.1.0", "--message", "v0.1.0"], repository)
    _ = (repository / "second.txt").write_text("second\n", encoding="utf-8")
    _ = _run(["git", "add", "second.txt"], repository)
    _ = _run(["git", "commit", "-m", "fix: second bugfix"], repository)
    _ = _run(
        [
            "uv",
            "run",
            "--project",
            str(REPO_FOLDER),
            "--locked",
            "cz",
            "bump",
            "0.1.1",
            "--version-files-only",
            "--changelog",
            "--check-consistency",
            "--yes",
        ],
        repository,
    )
    _ = _run(["git", "add", "pyproject.toml", "uv.lock", "CHANGELOG.md"], repository)
    _ = _run(["git", "commit", "-m", "chore(release): v0.1.1"], repository)

    second_section = extract_changelog_section(repository / "CHANGELOG.md", "0.1.1")
    assert "## v0.1.1 (" in second_section
    assert "second bugfix" in second_section
    assert "## v0.1.0 (" not in second_section


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_rendered_nox_release_cli_runs_end_to_end_without_mocks(robust_demo: Path, tmp_path: Path) -> None:
    repository = tmp_path / "real-nox-release-project"
    _ = shutil.copytree(robust_demo, repository)
    _ = _run(["uv", "lock", "--offline"], repository)
    _ = _run(["git", "init", "--initial-branch", "main"], repository)
    _ = _run(["git", "config", "user.name", "Release Test"], repository)
    _ = _run(["git", "config", "user.email", "release-test@example.invalid"], repository)
    _ = _run(["git", "config", "commit.gpgsign", "false"], repository)
    _ = _run(["git", "config", "tag.gpgsign", "false"], repository)
    _ = _run(["git", "config", "core.hooksPath", str(repository / ".git" / "hooks")], repository)
    _ = _run(["git", "add", "."], repository)
    _ = _run(["git", "commit", "-m", "chore: initialize project"], repository)
    _ = _run(["git", "checkout", "-b", "develop", "main"], repository)
    _ = (repository / "feature.txt").write_text("feature\n", encoding="utf-8")
    _ = _run(["git", "add", "feature.txt"], repository)
    _ = _run(["git", "commit", "-m", "feat: add feature"], repository)

    nox_prefix = ["uv", "run", "--locked", "--only-group", "automation", "nox"]
    _ = _run([*nox_prefix, "-s", "release-preview"], repository)
    _ = _run([*nox_prefix, "-s", "release-prepare"], repository)
    assert _run(["git", "symbolic-ref", "--short", "HEAD"], repository).stdout.strip() == "release/0.1.0"
    assert _run(["git", "log", "-1", "--format=%s"], repository).stdout.strip() == "chore(release): v0.1.0"
    assert _run(["git", "status", "--porcelain"], repository).stdout.strip() == ""

    _ = _run([*nox_prefix, "-s", "release-check"], repository)
    _ = _run([*nox_prefix, "-s", "release-notes"], repository)
    notes_text = (repository / "release-notes.md").read_text(encoding="utf-8")
    (repository / "release-notes.md").unlink()
    _ = _run(["git", "checkout", "main"], repository)
    _ = _run(["git", "merge", "--no-ff", "release/0.1.0", "-m", "Merge release/0.1.0"], repository)
    _ = _run([*nox_prefix, "-s", "release-tag"], repository)
    _ = _run([*nox_prefix, "-s", "release-check", "--", "--tag", "v0.1.0", "--main-ref", "main"], repository)

    assert "## v0.1.0 (" in notes_text
    assert "add feature" in notes_text

    _ = _run(["git", "checkout", "-b", "hotfix/fix-bug", "main"], repository)
    _ = (repository / "hotfix.txt").write_text("fix\n", encoding="utf-8")
    _ = _run(["git", "add", "hotfix.txt"], repository)
    _ = _run(["git", "commit", "-m", "fix: urgent bug"], repository)
    _ = _run([*nox_prefix, "-s", "release-prepare", "--", "patch"], repository)
    assert _run(["git", "symbolic-ref", "--short", "HEAD"], repository).stdout.strip() == "hotfix/fix-bug"
    assert _run(["git", "log", "-1", "--format=%s"], repository).stdout.strip() == "chore(release): v0.1.1"
    assert _run(["git", "status", "--porcelain"], repository).stdout.strip() == ""
    _ = _run([*nox_prefix, "-s", "release-check"], repository)
    assert "## v0.1.1 (" in (repository / "CHANGELOG.md").read_text(encoding="utf-8")
