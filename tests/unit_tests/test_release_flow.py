import importlib.util
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Protocol
from typing import cast

import nox
import pytest
import toml
from nox.registry import get


_PORTABLE_RELEASE_SESSIONS = (
    "prepare_release",
    "validate_release",
    "validate_release_tag",
    "build_release",
    "smoke_test_release",
    "validate_release_sdist",
    "release_notes",
    "publish_python",
)


class _NoxSessionFunction(Protocol):
    def __call__(self, session: object) -> None: ...


class _RecordingNoxSession:
    def __init__(self, posargs: list[str]) -> None:
        self.posargs = posargs
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def run(self, *arguments: object, **options: object) -> None:
        self.calls.append((arguments, options))


@pytest.fixture
def rendered_release_noxfile(robust_demo: Path) -> Iterator[ModuleType]:
    module_name = "_rendered_noxfile_for_release_flow_tests"
    module_path = robust_demo / "noxfile.py"
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    registry = get()
    previous_registry = registry.copy()
    previous_venv_backend = nox.options.default_venv_backend
    compatibility_variable = "PYO3_USE_ABI3_FORWARD_COMPATIBILITY"
    previous_compatibility_value = os.environ.get(compatibility_variable)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        _ = sys.modules.pop(module_name, None)
        registry.clear()
        registry.update(previous_registry)
        nox.options.default_venv_backend = previous_venv_backend
        if previous_compatibility_value is None:
            _ = os.environ.pop(compatibility_variable, None)
        else:
            os.environ[compatibility_variable] = previous_compatibility_value


def _session_function(module: ModuleType, name: str) -> _NoxSessionFunction:
    function = getattr(module, name, None)
    assert callable(function)
    return cast("_NoxSessionFunction", function)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("session_name", _PORTABLE_RELEASE_SESSIONS)
def test_release_session_delegates_to_local_cli(
    rendered_release_noxfile: ModuleType,
    session_name: str,
) -> None:
    session = _RecordingNoxSession(["--example", "value"])

    _session_function(rendered_release_noxfile, session_name)(session)

    assert session.calls == [
        (
            (
                "uv",
                "run",
                "--locked",
                "python",
                "-m",
                "scripts.release_tools",
                session_name.replace("_", "-"),
                "--example",
                "value",
            ),
            {"external": True},
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize("session_name", ["publish_rust", "check_rust_semver"])
def test_public_rust_release_session_delegates_to_local_cli(
    rendered_release_noxfile: ModuleType,
    session_name: str,
) -> None:
    session = _RecordingNoxSession([])

    _session_function(rendered_release_noxfile, session_name)(session)

    assert session.calls == [
        (
            (
                "uv",
                "run",
                "--locked",
                "python",
                "-m",
                "scripts.release_tools",
                session_name.replace("_", "-"),
            ),
            {"external": True},
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False], indirect=True)
@pytest.mark.parametrize("session_name", ["publish_rust", "check_rust_semver"])
def test_public_rust_release_session_is_absent_when_core_is_private(
    rendered_release_noxfile: ModuleType,
    session_name: str,
) -> None:
    assert not hasattr(rendered_release_noxfile, session_name)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_commitizen_owns_version_and_changelog(robust_demo: Path) -> None:
    config = toml.load(robust_demo / ".cz.toml")["tool"]["commitizen"]

    assert {
        "version_provider": config["version_provider"],
        "version_scheme": config["version_scheme"],
        "update_changelog_on_bump": config["update_changelog_on_bump"],
        "tag_format": config["tag_format"],
    } == {
        "version_provider": "uv",
        "version_scheme": "semver2",
        "update_changelog_on_bump": True,
        "tag_format": "v$version",
    }


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_commitizen_synchronizes_cargo_only_for_maturin(
    robust_demo: Path,
    robust_demo__add_rust_extension: bool,
) -> None:
    config = toml.load(robust_demo / ".cz.toml")["tool"]["commitizen"]

    assert config.get("version_files") == (["rust/Cargo.toml:version"] if robust_demo__add_rust_extension else None)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_release_tools_entrypoint_renders_for_all_project_types(robust_demo: Path) -> None:
    package = robust_demo / "scripts" / "release_tools"

    assert (package / "__main__.py").is_file()
