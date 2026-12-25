import io
import os
import shutil
import subprocess
import tarfile
from collections.abc import Callable
from collections.abc import Generator
from pathlib import Path
from typing import cast

import pytest

from tests.plugins.release_tools import ArtifactBuildingRunner
from tests.plugins.release_tools import RecordingRunner
from tests.plugins.release_tools import RenderedReleaseTools
from tests.plugins.release_tools import SymlinkLoopPath
from tests.plugins.release_tools import write_valid_sdist


class _UnglobbablePath(type(Path())):
    def glob(self, pattern: str) -> Generator[Path, None, None]:
        del pattern
        raise OSError("filesystem unavailable")


class _UnresolvablePath(type(Path())):
    def resolve(self, strict: bool = False) -> Path:
        del strict
        raise OSError("filesystem unavailable")


class _UnstatrablePath(type(Path())):
    def resolve(self, strict: bool = False) -> Path:
        del strict
        return self

    def is_file(self) -> bool:
        raise OSError("filesystem unavailable")


def _git(repository: Path, *arguments: str) -> str:
    git = shutil.which("git")
    assert git is not None
    completed = subprocess.run(  # noqa: S603 - arguments are fixed by each test case.
        [git, *arguments],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout.strip()


@pytest.fixture
def release_repository(tmp_path: Path) -> Path:
    repository = tmp_path / "repository"
    repository.mkdir()
    _git(repository, "init", "--initial-branch=main")
    _git(repository, "config", "user.name", "Release Test")
    _git(repository, "config", "user.email", "release-test@example.invalid")
    (repository / "project.txt").write_text("initial\n", encoding="utf-8")
    _git(repository, "add", "project.txt")
    _git(repository, "commit", "-m", "initial")
    return repository


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_distribution_artifacts_and_pep440_parsing(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
) -> None:
    wheel = tmp_path / "My_Pkg-1.2.3rc1-py3-none-any.whl"
    sdist = tmp_path / "my_pkg-1.2.3rc1.tar.gz"
    wheel.write_bytes(b"wheel")
    sdist.write_bytes(b"sdist")
    (tmp_path / "ignored.txt").write_text("ignored", encoding="utf-8")

    assert (
        release_tools.artifacts.distribution_artifacts(tmp_path),
        release_tools.artifacts.semver_to_pep440("1.2.3-rc.1"),
        release_tools.artifacts.parse_distribution_filename(wheel),
        release_tools.artifacts.parse_distribution_filename(sdist),
    ) == (
        (wheel, sdist),
        "1.2.3rc1",
        ("my-pkg", "1.2.3rc1"),
        ("my-pkg", "1.2.3rc1"),
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("path_type", [_UnresolvablePath, _UnstatrablePath, SymlinkLoopPath])
def test_validated_distribution_translates_inspection_failure(
    release_tools: RenderedReleaseTools,
    path_type: type[Path],
) -> None:
    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.artifacts.validated_distribution(path_type("uninspectable.whl"))


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_distribution_artifacts_translates_discovery_failure(release_tools: RenderedReleaseTools) -> None:
    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.artifacts.distribution_artifacts(_UnglobbablePath("unreadable"))


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    ("has_rust", "expected_import"),
    [(False, "import public_import"), (True, "import public_import, public_import._native")],
)
def test_check_artifact_for_wheel_runs_outside_checkout(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
    has_rust: bool,
    expected_import: str,
) -> None:
    artifact = tmp_path / "example-1.2.3-py3-none-any.whl"
    artifact.write_bytes(b"wheel")
    runner = RecordingRunner()

    release_tools.smoke.check_artifact(
        runner,
        release_configuration_factory(tmp_path, package_name="public_import", has_rust_extension=has_rust),
        release_tools.model.ArtifactCheckRequest(artifact, "3.12"),
    )

    environment = cast("Path", runner.calls[1][2])
    expected_python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    assert runner.calls == [
        (
            "uv",
            "run",
            "--locked",
            "--no-install-project",
            "--only-group",
            "dev",
            "twine",
            "check",
            "--strict",
            artifact.resolve(),
        ),
        ("uv", "venv", environment, "--python", "3.12"),
        ("uv", "pip", "install", "--python", environment, artifact.resolve()),
        (expected_python, "-c", expected_import),
    ]
    assert runner.cwds[-1] == environment.parent


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_check_artifact_for_sdist_unpacks_builds_isolated_wheel_and_installs(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    sdist = tmp_path / "example-1.2.3.tar.gz"
    write_valid_sdist(sdist)
    runner = ArtifactBuildingRunner()

    release_tools.smoke.check_artifact(
        runner,
        release_configuration_factory(tmp_path, package_name="public_import"),
        release_tools.model.ArtifactCheckRequest(sdist, "3.10"),
    )

    assert any(call[:3] == ("uv", "build", "--wheel") for call in runner.calls)
    assert list(tmp_path.glob("*.whl")) == []


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_check_artifact_rejects_path_traversal_in_sdist(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    sdist = tmp_path / "malicious-1.2.3.tar.gz"
    with tarfile.open(sdist, mode="w:gz") as archive:
        payload = b"bad"
        info = tarfile.TarInfo(name="../escape.txt")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))

    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.smoke.check_artifact(
            RecordingRunner(),
            release_configuration_factory(tmp_path),
            release_tools.model.ArtifactCheckRequest(sdist, "3.10"),
        )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    ("tag", "version", "expected_prerelease"),
    [("v1.2.3", "1.2.3", False), ("v1.2.3-rc.1", "1.2.3-rc.1", True)],
)
def test_check_release_tag_accepts_annotated_stable_and_rc_tags(
    release_tools: RenderedReleaseTools,
    release_repository: Path,
    tag: str,
    version: str,
    expected_prerelease: bool,
) -> None:
    head_sha = _git(release_repository, "rev-parse", "HEAD")
    _git(release_repository, "tag", "-a", tag, "-m", f"Release {tag}")
    runner = release_tools.process.CommandRunner(release_repository)

    parsed = release_tools.git.check_release_tag(
        runner,
        tag,
        expected_version=version,
        main_ref="main",
        expected_sha=head_sha,
    )

    assert (parsed.raw, parsed.version, parsed.is_prerelease) == (tag, version, expected_prerelease)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("bad_tag", ["v1.2.4", "1.2.3", "v1.2.3-alpha.1"])
def test_check_release_tag_rejects_invalid_or_mismatched_tag(
    release_tools: RenderedReleaseTools,
    release_repository: Path,
    bad_tag: str,
) -> None:
    runner = release_tools.process.CommandRunner(release_repository)

    with pytest.raises(release_tools.errors.GitReleaseError):
        release_tools.git.check_release_tag(runner, bad_tag, expected_version="1.2.3", main_ref="main")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_check_release_tag_rejects_lightweight_and_non_main_tags(
    release_tools: RenderedReleaseTools,
    release_repository: Path,
) -> None:
    runner = release_tools.process.CommandRunner(release_repository)
    _git(release_repository, "tag", "v1.2.3")
    with pytest.raises(release_tools.errors.GitReleaseError):
        release_tools.git.check_release_tag(runner, "v1.2.3", expected_version="1.2.3", main_ref="main")

    _git(release_repository, "switch", "-c", "unmerged")
    (release_repository / "extra.txt").write_text("extra\n", encoding="utf-8")
    _git(release_repository, "add", "extra.txt")
    _git(release_repository, "commit", "-m", "unmerged")
    _git(release_repository, "tag", "-a", "v1.2.4", "-m", "Release v1.2.4")
    _git(release_repository, "switch", "main")
    with pytest.raises(release_tools.errors.GitReleaseError):
        release_tools.git.check_release_tag(runner, "v1.2.4", expected_version="1.2.4", main_ref="main")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_create_release_tag_creates_annotated_tag_and_rejects_dirty_or_duplicate(
    release_tools: RenderedReleaseTools,
    release_repository: Path,
) -> None:
    runner = release_tools.process.CommandRunner(release_repository)

    created = release_tools.git.create_release_tag(runner, expected_version="1.2.3")
    assert (created, _git(release_repository, "cat-file", "-t", "refs/tags/v1.2.3")) == ("v1.2.3", "tag")

    with pytest.raises(release_tools.errors.GitReleaseError):
        release_tools.git.create_release_tag(runner, expected_version="1.2.3")

    (release_repository / "dirty.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(release_tools.errors.GitReleaseError):
        release_tools.git.create_release_tag(runner, expected_version="1.2.4")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_head_release_tag_handles_missing_non_release_and_annotated_tags(
    release_tools: RenderedReleaseTools,
    release_repository: Path,
) -> None:
    runner = release_tools.process.CommandRunner(release_repository)

    assert release_tools.git.head_release_tag(runner) is None

    _ = _git(release_repository, "tag", "non-release-checkpoint")
    assert release_tools.git.head_release_tag(runner) is None

    _ = _git(release_repository, "tag", "-a", "v1.2.3-rc.1", "-m", "RC")
    rc_tag = release_tools.git.head_release_tag(runner)
    assert rc_tag is not None
    assert (rc_tag.raw, rc_tag.is_prerelease) == ("v1.2.3-rc.1", True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_head_release_tag_rejects_lightweight_and_ambiguous_release_tags(
    release_tools: RenderedReleaseTools,
    release_repository: Path,
) -> None:
    runner = release_tools.process.CommandRunner(release_repository)
    _ = _git(release_repository, "tag", "v1.2.3")
    with pytest.raises(release_tools.errors.GitReleaseError):
        release_tools.git.head_release_tag(runner)

    _ = _git(release_repository, "tag", "-d", "v1.2.3")
    _ = _git(release_repository, "tag", "-a", "v1.2.3", "-m", "Stable")
    _ = _git(release_repository, "tag", "-a", "v1.2.3-rc.1", "-m", "RC")
    with pytest.raises(release_tools.errors.GitReleaseError):
        release_tools.git.head_release_tag(runner)
