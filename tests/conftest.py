"""Fixtures used in all tests for cookiecutter-robust-python."""

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any
from typing import Literal

import pytest
import toml
import yaml
from _pytest.fixtures import FixtureRequest
from _pytest.tmpdir import TempPathFactory
from cookiecutter.main import cookiecutter

from tests.constants import REPO_FOLDER


pytest_plugins: list[str] = ["pytester", "tests.plugins.release_tools"]


@pytest.fixture(scope="session")
def demos_folder(tmp_path_factory: TempPathFactory) -> Path:
    """Temp Folder used for storing demos while testing."""
    path: Path = tmp_path_factory.mktemp("demos")
    os.environ["COOKIECUTTER_ROBUST_PYTHON__DEMOS_CACHE_FOLDER"] = str(path)
    return path


@pytest.fixture(scope="session")
def robust_yaml(request: FixtureRequest, robust_file: str) -> dict[str, Any]:
    return getattr(request, "param", yaml.safe_load(robust_file))


@pytest.fixture(scope="session")
def robust_toml(request: FixtureRequest, robust_file: str) -> dict[str, Any]:
    return getattr(request, "param", toml.load(robust_file))


@pytest.fixture(scope="session")
def robust_file(request: FixtureRequest, robust_file__path: Path) -> str:
    text: str = robust_file__path.read_text()
    return getattr(request, "param", text)


@pytest.fixture(scope="session")
def robust_file__path(request: FixtureRequest, robust_demo: Path, robust_file__path__relative: str) -> Path:
    return getattr(request, "param", robust_demo / robust_file__path__relative)


@pytest.fixture(scope="session")
def robust_file__path__relative(request: FixtureRequest) -> str:
    return getattr(request, "param", "./pyproject.toml")


@pytest.fixture(scope="session")
def robust_demo(
    robust_demo__path: Path,
    robust_demo__extra_context: dict[str, Any],
    robust_demo__is_setup: bool,
    robust_demo__cookiecutter_config_file: Path,
) -> Path:
    cookiecutter(
        str(REPO_FOLDER),
        no_input=True,
        overwrite_if_exists=True,
        output_dir=str(robust_demo__path.parent),
        extra_context=robust_demo__extra_context,
        config_file=str(robust_demo__cookiecutter_config_file),
    )
    if robust_demo__is_setup:
        subprocess.run(
            ["nox", "-s", "setup-git"],  # noqa: S607
            cwd=robust_demo__path,
            capture_output=True,
        )
        subprocess.run(
            ["nox", "-s", "setup-venv"],  # noqa: S607
            cwd=robust_demo__path,
            capture_output=True,
        )
    return robust_demo__path


@pytest.fixture(scope="session")
def robust_demo__cookiecutter_config_file(demos_folder: Path) -> Path:
    state_folder = demos_folder / ".cookiecutter"
    config_file = state_folder / "config.yaml"
    state_folder.mkdir(parents=True)
    config_file.write_text(
        yaml.safe_dump(
            {
                "cookiecutters_dir": str(state_folder / "templates"),
                "replay_dir": str(state_folder / "replay"),
            }
        ),
        encoding="utf-8",
    )
    return config_file


@pytest.fixture(scope="session")
def robust_demo__path(
    demos_folder: Path,
    robust_demo__name: str,
    robust_demo__extra_context: dict[str, Any],
) -> Path:
    serialized_context = json.dumps(robust_demo__extra_context, sort_keys=True).encode()
    context_fingerprint = hashlib.sha256(serialized_context).hexdigest()[:12]
    return demos_folder / context_fingerprint / robust_demo__name


@pytest.fixture(scope="session")
def robust_demo__name(robust_demo__add_rust_extension: str, robust_demo__is_setup: bool) -> str:
    build: str = "maturin" if robust_demo__add_rust_extension else "python"
    name_parts: list[str] = ["robust", "python", "demo", build]
    if robust_demo__is_setup:
        name_parts.append("setup")
    return "-".join(name_parts)


@pytest.fixture(scope="session")
def robust_demo__extra_context(
    robust_demo__name: str,
    robust_demo__add_rust_extension: bool,
    robust_demo__repository_provider: Literal["github", "gitlab", "bitbucket"],
    robust_demo__rust_python_abi: Literal["abi3", "cpython"],
    robust_demo__publish_rust_package: bool,
    robust_demo__rust_project_name: str | None,
    robust_demo__rust_package_name: str | None,
    robust_demo__rust_version: str,
    robust_demo__min_python_version: str | None,
    robust_demo__max_python_version: str | None,
) -> dict[str, Any]:
    context: dict[str, Any] = {
        "project_name": robust_demo__name,
        "add_rust_extension": robust_demo__add_rust_extension,
        "repository_provider": robust_demo__repository_provider,
        "rust_python_abi": robust_demo__rust_python_abi,
        "publish_rust_package": robust_demo__publish_rust_package,
        "rust_version": robust_demo__rust_version,
    }
    if robust_demo__rust_project_name is not None:
        context["rust_project_name"] = robust_demo__rust_project_name
    if robust_demo__rust_package_name is not None:
        context["rust_package_name"] = robust_demo__rust_package_name
    if robust_demo__min_python_version is not None:
        context["min_python_version"] = robust_demo__min_python_version
    if robust_demo__max_python_version is not None:
        context["max_python_version"] = robust_demo__max_python_version
    return context


@pytest.fixture(scope="session")
def robust_demo__add_rust_extension(request: FixtureRequest) -> bool:
    return getattr(request, "param", False)


@pytest.fixture(scope="session")
def robust_demo__repository_provider(request: FixtureRequest) -> Literal["github", "gitlab", "bitbucket"]:
    return getattr(request, "param", "github")


@pytest.fixture(scope="session")
def robust_demo__rust_python_abi(request: FixtureRequest) -> Literal["abi3", "cpython"]:
    return getattr(request, "param", "abi3")


@pytest.fixture(scope="session")
def robust_demo__publish_rust_package(request: FixtureRequest) -> bool:
    return getattr(request, "param", False)


@pytest.fixture(scope="session")
def robust_demo__rust_project_name(request: FixtureRequest) -> str | None:
    return getattr(request, "param", None)


@pytest.fixture(scope="session")
def robust_demo__rust_package_name(request: FixtureRequest) -> str | None:
    return getattr(request, "param", None)


@pytest.fixture(scope="session")
def robust_demo__rust_version(request: FixtureRequest) -> str:
    return getattr(request, "param", "1.83")


@pytest.fixture(scope="session")
def robust_demo__min_python_version(request: FixtureRequest) -> str | None:
    return getattr(request, "param", None)


@pytest.fixture(scope="session")
def robust_demo__max_python_version(request: FixtureRequest) -> str | None:
    return getattr(request, "param", None)


@pytest.fixture(scope="session")
def robust_demo__is_setup(request: FixtureRequest) -> bool:
    return getattr(request, "param", True)
