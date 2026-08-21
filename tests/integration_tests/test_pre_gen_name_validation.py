from pathlib import Path
from typing import Any

import pytest
import toml
import yaml
from cookiecutter.exceptions import FailedHookException
from cookiecutter.main import cookiecutter

from tests.constants import REPO_FOLDER


def _render(tmp_path: Path, extra_context: dict[str, Any]) -> Path:
    state_folder = tmp_path / ".cookiecutter"
    config_file = state_folder / "config.yaml"
    state_folder.mkdir()
    config_file.write_text(
        yaml.safe_dump(
            {
                "cookiecutters_dir": str(state_folder / "templates"),
                "replay_dir": str(state_folder / "replay"),
            }
        ),
        encoding="utf-8",
    )
    cookiecutter(
        str(REPO_FOLDER),
        no_input=True,
        output_dir=str(tmp_path),
        extra_context=extra_context,
        config_file=str(config_file),
    )
    project_name = str(extra_context.get("project_name", "robust-python-demo"))
    return tmp_path / project_name


@pytest.mark.parametrize("package_name", ["valid_package", "package2"])
def test_validate_python_package_name_with_valid(tmp_path: Path, package_name: str) -> None:
    rendered = _render(tmp_path, {"package_name": package_name})

    assert rendered.is_dir()


@pytest.mark.parametrize("project_name", ["sample-project", "sample_project"])
def test_rust_binding_name_normalizes_source_project_name(tmp_path: Path, project_name: str) -> None:
    rendered = _render(
        tmp_path,
        {
            "project_name": project_name,
            "package_name": "sample_project",
            "add_rust_extension": True,
            "rust_project_name": "sample-project-core",
            "rust_package_name": "sample_project_core",
        },
    )

    manifest = toml.load(rendered / "rust/python/Cargo.toml")

    assert manifest["package"]["name"] == "sample-project-python"


@pytest.mark.parametrize("package_name", ["not-valid", "2package", "class", "name;echo", "name\nother"])
def test_validate_python_package_name_with_invalid(tmp_path: Path, package_name: str) -> None:
    with pytest.raises(FailedHookException):
        _render(tmp_path, {"package_name": package_name})


def test_validate_rust_names_with_valid(tmp_path: Path) -> None:
    rendered = _render(
        tmp_path,
        {
            "add_rust_extension": True,
            "rust_project_name": "acme-engine-core",
            "rust_package_name": "acme_engine_core",
        },
    )

    assert rendered.is_dir()


@pytest.mark.parametrize(
    "rust_project_name",
    ["acme_core", "acme--core"],
)
def test_validate_rust_names_with_invalid_project_name(tmp_path: Path, rust_project_name: str) -> None:
    with pytest.raises(FailedHookException):
        _render(
            tmp_path,
            {
                "add_rust_extension": True,
                "rust_project_name": rust_project_name,
                "rust_package_name": rust_project_name.replace("-", "_"),
            },
        )


@pytest.mark.parametrize("rust_package_name", ["acme-core", "2acme", "crate", "acme;echo", "acme\ncore"])
def test_validate_rust_names_with_invalid_package_name(tmp_path: Path, rust_package_name: str) -> None:
    with pytest.raises(FailedHookException):
        _render(
            tmp_path,
            {
                "add_rust_extension": True,
                "rust_project_name": "acme-core",
                "rust_package_name": rust_package_name,
            },
        )


def test_validate_rust_names_with_mismatched_forms(tmp_path: Path) -> None:
    with pytest.raises(FailedHookException):
        _render(
            tmp_path,
            {
                "add_rust_extension": True,
                "rust_project_name": "acme-core",
                "rust_package_name": "different_core",
            },
        )


@pytest.mark.parametrize("rust_version", ["1.83.0", "stable", "1.82"])
def test_validate_rust_version_with_invalid(tmp_path: Path, rust_version: str) -> None:
    with pytest.raises(FailedHookException):
        _render(
            tmp_path,
            {
                "add_rust_extension": True,
                "rust_version": rust_version,
            },
        )


def test_validate_python_package_name_does_not_execute_injected_source(tmp_path: Path) -> None:
    sentinel = tmp_path / "hook-injection-sentinel"
    sentinel_literal = sentinel.as_posix()
    package_name = f'valid";__import__("pathlib").Path("{sentinel_literal}").touch();#'
    rejected = False

    try:
        _render(tmp_path, {"package_name": package_name})
    except FailedHookException:
        rejected = True

    assert (rejected, sentinel.exists()) == (True, False)
