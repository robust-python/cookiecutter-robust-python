from pathlib import Path

import pytest


@pytest.mark.parametrize(
    argnames="removed_relative_path",
    argvalues=[".gitlab", ".gitlab-ci.yml", "bitbucket-pipelines.yml"],
)
@pytest.mark.parametrize(argnames="robust_demo__repository_provider", argvalues=["github"], indirect=True)
@pytest.mark.parametrize(argnames="robust_demo__is_setup", argvalues=[False], indirect=True)
def test_files_removed_for_github(robust_demo: Path, removed_relative_path: str) -> None:
    assert not (robust_demo / removed_relative_path).exists()


@pytest.mark.parametrize(argnames="removed_relative_path", argvalues=[".github", "bitbucket-pipelines.yml"])
@pytest.mark.parametrize(argnames="robust_demo__repository_provider", argvalues=["gitlab"], indirect=True)
@pytest.mark.parametrize(argnames="robust_demo__is_setup", argvalues=[False], indirect=True)
def test_files_removed_for_gitlab(robust_demo: Path, removed_relative_path: str) -> None:
    assert not (robust_demo / removed_relative_path).exists()


@pytest.mark.parametrize(argnames="removed_relative_path", argvalues=[".github", ".gitlab", ".gitlab-ci.yml"])
@pytest.mark.parametrize(argnames="robust_demo__repository_provider", argvalues=["bitbucket"], indirect=True)
@pytest.mark.parametrize(argnames="robust_demo__is_setup", argvalues=[False], indirect=True)
def test_files_removed_for_bitbucket(robust_demo: Path, removed_relative_path: str) -> None:
    assert not (robust_demo / removed_relative_path).exists()


@pytest.mark.parametrize(
    argnames="removed_relative_path",
    argvalues=[
        "rust",
        "src/robust_python_demo_python/_native.pyi",
        "scripts/check-rust-semver.py",
        ".github/workflows/lint-rust.yml",
        ".github/workflows/build-rust.yml",
        ".github/workflows/test-rust.yml",
        ".github/workflows/security-rust.yml",
    ],
)
@pytest.mark.parametrize(argnames="robust_demo__add_rust_extension", argvalues=[False], indirect=True, ids=["no-rust"])
@pytest.mark.parametrize(argnames="robust_demo__repository_provider", argvalues=["github"], indirect=True)
@pytest.mark.parametrize(argnames="robust_demo__is_setup", argvalues=[False], indirect=True)
def test_files_removed_for_no_rust_extension_on_github(robust_demo: Path, removed_relative_path: str) -> None:
    assert not (robust_demo / removed_relative_path).exists()


@pytest.mark.parametrize(
    argnames="removed_relative_path",
    argvalues=[
        ".gitlab/ci/lint-rust.yml",
        ".gitlab/ci/build-rust.yml",
        ".gitlab/ci/test-rust.yml",
        ".gitlab/ci/security-rust.yml",
    ],
)
@pytest.mark.parametrize(argnames="robust_demo__add_rust_extension", argvalues=[False], indirect=True, ids=["no-rust"])
@pytest.mark.parametrize(argnames="robust_demo__repository_provider", argvalues=["gitlab"], indirect=True)
@pytest.mark.parametrize(argnames="robust_demo__is_setup", argvalues=[False], indirect=True)
def test_rust_gitlab_includes_removed_for_pure_python(robust_demo: Path, removed_relative_path: str) -> None:
    assert not (robust_demo / removed_relative_path).exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
def test_check_rust_semver_script_matches_public_rust_flags(
    robust_demo: Path,
    robust_demo__add_rust_extension: bool,
    robust_demo__publish_rust_package: bool,
) -> None:
    semver_script = robust_demo / "scripts/check-rust-semver.py"

    assert (robust_demo / "scripts/release.py").is_file()
    assert (robust_demo / "scripts/release-artifacts.py").is_file()
    assert semver_script.is_file() is (robust_demo__add_rust_extension and robust_demo__publish_rust_package)
    assert not (robust_demo / "scripts/release_tools").exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_retired_legacy_files_are_absent_and_codecov_is_retained(robust_demo: Path) -> None:
    assert (
        (robust_demo / ".safety-policy.yml").exists(),
        (robust_demo / ".github/workflows/release-publish-v2.yml").exists(),
        (robust_demo / ".github/workflows/.python-version").exists(),
        (robust_demo / "docs/requirements.txt").exists(),
        (robust_demo / "scripts/check_rust_semver.py").exists(),
        (robust_demo / "codecov.yml").is_file(),
    ) == (False, False, False, False, False, True)
