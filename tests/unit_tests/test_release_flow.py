from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from types import SimpleNamespace
from typing import Protocol
from typing import cast

import pytest
import toml

from tests.util import load_toml
from tests.util import loaded_rendered_noxfile


_PORTABLE_RELEASE_DELEGATIONS = (
    ("release_prepare_python", "prepare-python"),
    ("release_check", "check"),
    ("release_check_tag", "check-tag"),
    ("release_tag", "tag"),
    ("release_notes", "notes"),
    ("build_python_sdist", "build-sdist"),
    ("build_python_wheel", "build-wheel"),
    ("check_python_artifact", "check-artifact"),
    ("release_bundle", "bundle"),
    ("publish_python", "publish-python"),
)


class _NoxSessionFunction(Protocol):
    def __call__(self, session: object) -> None: ...


class _RecordingNoxSession:
    def __init__(self, posargs: list[str], *, run_output: str | None = None, python: str = "3.14") -> None:
        self.posargs: list[str] = posargs
        self.run_output: str | None = run_output
        self.python: str = python
        self.virtualenv: SimpleNamespace = SimpleNamespace(location="fake-venv")
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        self.install_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        self.notifications: list[tuple[str, list[str] | None]] = []

    def run(self, *arguments: object, **options: object) -> str | None:
        self.calls.append((arguments, options))
        return self.run_output

    def run_install(self, *arguments: object, **options: object) -> None:
        self.install_calls.append((arguments, options))

    def notify(self, target: str, posargs: list[str] | None = None) -> None:
        self.notifications.append((target, posargs))

    def error(self, message: str) -> None:
        raise RuntimeError(message)


@pytest.fixture
def rendered_release_noxfile(robust_demo: Path) -> Iterator[ModuleType]:
    with loaded_rendered_noxfile(robust_demo, module_prefix="_rendered_noxfile_release_flow") as module:
        yield module


def _session_function(module: ModuleType, name: str) -> _NoxSessionFunction:
    function = getattr(module, name, None)
    assert callable(function)
    return cast("_NoxSessionFunction", function)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize(("function_name", "cli_command"), _PORTABLE_RELEASE_DELEGATIONS)
def test_release_session_delegates_to_locked_dev_cli(
    rendered_release_noxfile: ModuleType,
    function_name: str,
    cli_command: str,
) -> None:
    session = _RecordingNoxSession(["--example", "value"])

    _session_function(rendered_release_noxfile, function_name)(session)

    assert session.calls == [
        (
            (
                "uv",
                "run",
                "--locked",
                "--only-group",
                "dev",
                "python",
                "-m",
                "scripts.release_tools",
                cli_command,
                "--example",
                "value",
            ),
            {"external": True},
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_release_prepare_notifies_language_sessions_with_single_resolved_version(
    rendered_release_noxfile: ModuleType,
    robust_demo__add_rust_extension: bool,
) -> None:
    session = _RecordingNoxSession(["minor"], run_output="1.2.0\n")

    _session_function(rendered_release_noxfile, "release_prepare")(session)

    expected_notifications = [("release-prepare-python", ["1.2.0"])]
    if robust_demo__add_rust_extension:
        expected_notifications.append(("release-prepare-rust", ["1.2.0"]))
    assert session.notifications == expected_notifications


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize(
    ("function_name", "cli_command"),
    [("publish_rust", "publish-rust"), ("check_rust_semver", "check-rust-semver"), ("package_rust", "package-rust")],
)
def test_public_rust_release_session_delegates_to_local_cli(
    rendered_release_noxfile: ModuleType,
    function_name: str,
    cli_command: str,
) -> None:
    session = _RecordingNoxSession([])

    _session_function(rendered_release_noxfile, function_name)(session)

    assert session.calls == [
        (
            (
                "uv",
                "run",
                "--locked",
                "--only-group",
                "dev",
                "python",
                "-m",
                "scripts.release_tools",
                cli_command,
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
def test_pyproject_declares_automation_dependency_group(robust_demo: Path) -> None:
    groups = load_toml(robust_demo / "pyproject.toml")["dependency-groups"]

    assert (
        any(str(dep).startswith("nox") for dep in groups["automation"]),
        {"include-group": "automation"} in groups["dev"],
        any(isinstance(dep, str) and dep.startswith("typer") for dep in groups["dev"]),
    ) == (True, True, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_nox_aggregates_notify_every_python_version_and_coverage(
    rendered_release_noxfile: ModuleType,
    robust_demo__add_rust_extension: bool,
) -> None:
    versions = cast("list[str]", getattr(rendered_release_noxfile, "PYTHON_VERSIONS", []))
    typecheck_session = _RecordingNoxSession([])
    test_session = _RecordingNoxSession([])

    _session_function(rendered_release_noxfile, "typecheck_all")(typecheck_session)
    _session_function(rendered_release_noxfile, "test_all")(test_session)

    expected_typecheck = [(f"typecheck-python-{v}", None) for v in versions]
    expected_test = [(f"test-python-{v}", None) for v in versions]
    if robust_demo__add_rust_extension:
        expected_typecheck.append(("typecheck-rust", None))
        expected_test.append(("test-rust", None))
    expected_test.append(("coverage", None))
    assert (typecheck_session.notifications, test_session.notifications) == (expected_typecheck, expected_test)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_nox_sync_session_isolates_docs_group_from_default_dev_group(
    rendered_release_noxfile: ModuleType,
) -> None:
    session = _RecordingNoxSession([])

    _session_function(rendered_release_noxfile, "build_docs")(session)

    assert session.install_calls == [
        (
            ("uv", "sync", "--locked", "--active", "--no-default-groups", "--group", "docs"),
            {"env": {"UV_PROJECT_ENVIRONMENT": "fake-venv"}},
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_nox_build_python_supplies_host_target_for_maturin(
    rendered_release_noxfile: ModuleType,
    robust_demo__add_rust_extension: bool,
) -> None:
    session = _RecordingNoxSession([])

    _session_function(rendered_release_noxfile, "build_python")(session)

    assert session.notifications[0] == ("build-python-sdist", None)
    wheel_target, wheel_args = session.notifications[1]
    assert wheel_target == "build-python-wheel"
    assert wheel_args is not None
    assert ("--target" in wheel_args) is robust_demo__add_rust_extension


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_nox_release_publish_rejects_testpypi_rehearsal(rendered_release_noxfile: ModuleType) -> None:
    session = _RecordingNoxSession(["--index", "testpypi", "dist/a.whl"])

    with pytest.raises(RuntimeError, match="TestPyPI"):
        _session_function(rendered_release_noxfile, "release_publish")(session)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_nox_coverage_remaps_src_and_pins_coverage_file_env(
    robust_demo: Path,
    rendered_release_noxfile: ModuleType,
    tmp_path: Path,
) -> None:
    coveragerc = (robust_demo / ".coveragerc").read_text(encoding="utf-8")
    data_dir = tmp_path / "results"
    case_dir = data_dir / "linux-x64-py314"
    case_dir.mkdir(parents=True)
    _ = (case_dir / "coverage.data").write_bytes(b"")
    session = _RecordingNoxSession(["--data-dir", str(data_dir)])

    _session_function(rendered_release_noxfile, "coverage")(session)

    assert "*/src" in coveragerc
    assert all("COVERAGE_FILE" in cast("dict[str, str]", options.get("env", {})) for _, options in session.calls)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_default_tooling_python_aligns_with_max_python_version(
    robust_demo: Path,
    rendered_release_noxfile: ModuleType,
) -> None:
    namespace = vars(rendered_release_noxfile)
    python_versions = cast("list[str]", namespace["PYTHON_VERSIONS"])
    default_python = cast("str", namespace["DEFAULT_PYTHON_VERSION"])
    setup_venv_source = (robust_demo / "scripts" / "setup-venv.py").read_text(encoding="utf-8")

    assert default_python == python_versions[-1]
    assert f'default="{default_python}"' in setup_venv_source


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_nox_audit_python_uses_isolated_cache_dir_unless_overridden(
    rendered_release_noxfile: ModuleType,
) -> None:
    default_session = _RecordingNoxSession([])
    _session_function(rendered_release_noxfile, "audit_python")(default_session)
    pip_audit_default = default_session.calls[-1][0]

    custom_session = _RecordingNoxSession(["--cache-dir", "custom-cache"])
    _session_function(rendered_release_noxfile, "audit_python")(custom_session)
    pip_audit_custom = custom_session.calls[-1][0]

    assert pip_audit_default.count("--cache-dir") == 1
    assert pip_audit_custom.count("--cache-dir") == 1
    assert "custom-cache" in pip_audit_custom
