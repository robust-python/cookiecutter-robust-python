import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from types import SimpleNamespace
from typing import NoReturn
from typing import Protocol
from typing import cast

import pytest
import toml

from tests.util import load_toml
from tests.util import loaded_rendered_noxfile


_ISOLATED_RELEASE_SCRIPT_SESSIONS = (
    ("release_prepare", "release.py", "prepare"),
    ("release_check", "release.py", "check"),
    ("release_notes", "release.py", "notes"),
    ("release_bundle", "release-artifacts.py", "bundle"),
)

_BUILD_PYTHON_SESSIONS = (
    ("build_python", "build-python"),
    ("build_python_sdist", "build-sdist"),
    ("build_python_wheel", "build-wheel"),
)

_UVX_NO_PYTHON_SESSIONS = (
    ("format_python", ("uvx", "ruff", "format")),
    ("lint_python", ("uvx", "ruff", "check")),
    ("security_python", ("uvx", "bandit")),
)


class _NoxSessionFunction(Protocol):
    def __call__(self, session: object) -> None: ...


class _ParseOptionalPath(Protocol):
    def __call__(self, session: object, option: str) -> tuple[Path | None, list[str]]: ...


class _SessionError(Exception):
    pass


class _SessionSkippedError(Exception):
    pass


class _RecordingNoxSession:
    def __init__(
        self,
        posargs: list[str],
        *,
        run_output: str | None = None,
        run_outputs: dict[tuple[object, ...], str] | None = None,
        python: str = "3.14",
    ) -> None:
        self.posargs: list[str] = posargs
        self.run_output: str | None = run_output
        self.run_outputs: dict[tuple[object, ...], str] = run_outputs or {}
        self.python: str = python
        self.virtualenv: SimpleNamespace = SimpleNamespace(location="fake-venv")
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        self.install_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        self.logs: list[str] = []

    def log(self, message: str) -> None:
        self.logs.append(message)

    def run(self, *arguments: object, **options: object) -> str | None:
        self.calls.append((arguments, options))
        if arguments in self.run_outputs:
            return self.run_outputs[arguments]
        return self.run_output

    def run_install(self, *arguments: object, **options: object) -> None:
        self.install_calls.append((arguments, options))

    def error(self, message: str) -> NoReturn:
        raise _SessionError(message)

    def skip(self, message: str) -> NoReturn:
        raise _SessionSkippedError(message)


@pytest.fixture
def rendered_release_noxfile(robust_demo: Path) -> Iterator[ModuleType]:
    with loaded_rendered_noxfile(robust_demo, module_prefix="_rendered_noxfile_release_flow") as module:
        yield module


def _session_function(module: ModuleType, name: str) -> _NoxSessionFunction:
    function = getattr(module, name, None)
    assert callable(function)
    return cast("_NoxSessionFunction", function)


def _list_nox_sessions(noxfile: Path, *extra_args: str) -> list[dict[str, object]]:
    completed = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "nox", "--list-sessions", "--json", "-f", str(noxfile), *extra_args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    payload = cast("object", json.loads(completed.stdout))
    assert isinstance(payload, list)
    return cast("list[dict[str, object]]", payload)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize(("function_name", "script_name", "subcommand"), _ISOLATED_RELEASE_SCRIPT_SESSIONS)
def test_release_session_runs_in_isolated_dev_venv_without_uv_run(
    robust_demo: Path,
    rendered_release_noxfile: ModuleType,
    function_name: str,
    script_name: str,
    subcommand: str,
) -> None:
    session = _RecordingNoxSession(["--example", "value"])
    func = _session_function(rendered_release_noxfile, function_name)

    func(session)

    assert getattr(func, "python", None) == vars(rendered_release_noxfile)["DEFAULT_PYTHON_VERSION"]
    assert session.install_calls == [
        (
            ("uv", "sync", "--locked", "--active", "--no-install-project", "--only-group", "dev"),
            {"env": {"UV_PROJECT_ENVIRONMENT": "fake-venv"}},
        )
    ]
    assert session.calls == [
        (
            ("python", robust_demo.resolve() / "scripts" / script_name, subcommand, "--example", "value"),
            {},
        )
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize(("function_name", "subcommand"), _BUILD_PYTHON_SESSIONS)
def test_build_python_sessions_skip_venv_for_pure_python_and_sync_dev_for_maturin(
    robust_demo: Path,
    rendered_release_noxfile: ModuleType,
    robust_demo__add_rust_extension: bool,
    function_name: str,
    subcommand: str,
) -> None:
    session = _RecordingNoxSession(["--out-dir", "dist/out"])
    func = _session_function(rendered_release_noxfile, function_name)

    func(session)

    expected_script = robust_demo.resolve() / "scripts" / "release-artifacts.py"
    if robust_demo__add_rust_extension:
        assert getattr(func, "python", None) == vars(rendered_release_noxfile)["DEFAULT_PYTHON_VERSION"]
        assert len(session.install_calls) == 1
        assert session.calls == [(("python", expected_script, subcommand, "--out-dir", "dist/out"), {})]
    else:
        assert getattr(func, "python", None) is False
        assert session.install_calls == []
        assert session.calls == [
            ((sys.executable, expected_script, subcommand, "--out-dir", "dist/out"), {"external": True})
        ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
@pytest.mark.parametrize(("function_name", "expected_prefix"), _UVX_NO_PYTHON_SESSIONS)
def test_standalone_tool_sessions_use_python_false_and_uvx(
    rendered_release_noxfile: ModuleType,
    function_name: str,
    expected_prefix: tuple[str, ...],
) -> None:
    session = _RecordingNoxSession([])
    func = _session_function(rendered_release_noxfile, function_name)

    func(session)

    assert getattr(func, "python", None) is False
    assert session.install_calls == []
    assert session.calls[0][0][: len(expected_prefix)] == expected_prefix
    assert session.calls[0][1].get("external") is True


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize(
    ("session_name", "expected_command_head"),
    [
        ("package_rust", ("cargo", "package", "--locked", "--manifest-path")),
        ("check_rust_semver", (sys.executable,)),
    ],
    ids=["package-rust", "check-rust-semver"],
)
def test_rust_no_venv_release_sessions_use_python_false(
    rendered_release_noxfile: ModuleType,
    session_name: str,
    expected_command_head: tuple[str, ...],
) -> None:
    session = _RecordingNoxSession([])
    func = _session_function(rendered_release_noxfile, session_name)

    func(session)

    assert getattr(func, "python", None) is False
    assert session.install_calls == []
    assert session.calls[0][1].get("external") is True
    assert session.calls[0][0][: len(expected_command_head)] == expected_command_head


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_nox_release_tag_creates_annotated_tag_and_enforces_preconditions(
    rendered_release_noxfile: ModuleType,
) -> None:
    func = _session_function(rendered_release_noxfile, "release_tag")

    ok_session = _RecordingNoxSession(
        [],
        run_outputs={
            ("git", "status", "--porcelain", "--untracked-files=normal"): "",
            ("cz", "version", "--project"): "1.2.0\n",
            ("git", "tag", "--list", "v1.2.0"): "",
        },
    )
    func(ok_session)
    assert ok_session.calls[-1] == (
        ("git", "tag", "--annotate", "v1.2.0", "--message", "Release v1.2.0"),
        {"external": True},
    )

    dirty_session = _RecordingNoxSession(
        [], run_outputs={("git", "status", "--porcelain", "--untracked-files=normal"): "?? dirty.txt\n"}
    )
    with pytest.raises(_SessionError, match="Working tree is not clean"):
        func(dirty_session)

    dup_session = _RecordingNoxSession(
        [],
        run_outputs={
            ("git", "status", "--porcelain", "--untracked-files=normal"): "",
            ("cz", "version", "--project"): "1.2.0\n",
            ("git", "tag", "--list", "v1.2.0"): "v1.2.0\n",
        },
    )
    with pytest.raises(_SessionError, match="already exists"):
        func(dup_session)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_nox_publish_python_validates_guards_prereleases_and_uploads(
    rendered_release_noxfile: ModuleType,
    tmp_path: Path,
) -> None:
    func = _session_function(rendered_release_noxfile, "publish_python")
    stable = tmp_path / "demo-1.2.3-py3-none-any.whl"
    rc = tmp_path / "demo-1.2.3rc1-py3-none-any.whl"
    _ = stable.write_bytes(b"wheel")
    _ = rc.write_bytes(b"wheel")

    rc_pypi = _RecordingNoxSession(
        ["--index", "pypi", str(rc)], run_outputs={("git", "tag", "--points-at", "HEAD"): ""}
    )
    with pytest.raises(_SessionError, match="Refusing to publish prerelease artifact"):
        func(rc_pypi)

    rc_tag = _RecordingNoxSession(
        ["--index", "pypi", str(stable)],
        run_outputs={("git", "tag", "--points-at", "HEAD"): "v1.2.3-rc.1\n"},
    )
    with pytest.raises(_SessionError, match="Refusing to publish prerelease tag"):
        func(rc_tag)

    conflict = _RecordingNoxSession(["--index", "testpypi", "--publish-url", "https://example.invalid", str(stable)])
    with pytest.raises(_SessionError, match="Do not combine"):
        func(conflict)

    testpypi = _RecordingNoxSession(["--index", "testpypi", "--trusted-publishing", "never", str(rc)])
    func(testpypi)
    assert testpypi.calls[-2][0] == ("twine", "check", "--strict", rc.resolve())
    assert testpypi.calls[-1][0] == (
        "uv",
        "publish",
        "--trusted-publishing",
        "never",
        "--publish-url",
        "https://test.pypi.org/legacy/",
        rc.resolve(),
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_nox_publish_rust_requires_stable_annotated_tag_matching_commitizen(
    rendered_release_noxfile: ModuleType,
) -> None:
    func = _session_function(rendered_release_noxfile, "publish_rust")

    ok = _RecordingNoxSession(
        [],
        run_outputs={
            ("git", "tag", "--points-at", "HEAD"): "v1.2.3\n",
            ("git", "cat-file", "-t", "refs/tags/v1.2.3"): "tag\n",
            ("cz", "version", "--project"): "1.2.3\n",
        },
    )
    func(ok)
    assert ok.calls[-1][0][:4] == ("cargo", "publish", "--locked", "--manifest-path")

    rc_session = _RecordingNoxSession(
        [],
        run_outputs={
            ("git", "tag", "--points-at", "HEAD"): "v1.2.3-rc.1\n",
            ("git", "cat-file", "-t", "refs/tags/v1.2.3-rc.1"): "tag\n",
        },
    )
    with pytest.raises(_SessionError, match="release candidate"):
        func(rc_session)

    lightweight = _RecordingNoxSession(
        [],
        run_outputs={
            ("git", "tag", "--points-at", "HEAD"): "v1.2.3\n",
            ("git", "cat-file", "-t", "refs/tags/v1.2.3"): "commit\n",
        },
    )
    with pytest.raises(_SessionError, match="must be annotated"):
        func(lightweight)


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
@pytest.mark.parametrize(
    "removed_session",
    [
        "release_prepare_python",
        "release_prepare_rust",
        "release_check_tag",
        "check_python_artifact",
        "release_publish",
    ],
)
def test_retired_redundant_release_sessions_are_absent(
    rendered_release_noxfile: ModuleType,
    removed_session: str,
) -> None:
    assert not hasattr(rendered_release_noxfile, removed_session)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_release_preview_uses_locked_dev_venv_commitizen(rendered_release_noxfile: ModuleType) -> None:
    session = _RecordingNoxSession(["--increment", "MINOR"])
    func = _session_function(rendered_release_noxfile, "release_preview")

    func(session)

    assert getattr(func, "python", None) == vars(rendered_release_noxfile)["DEFAULT_PYTHON_VERSION"]
    assert session.install_calls == [
        (
            ("uv", "sync", "--locked", "--active", "--no-install-project", "--only-group", "dev"),
            {"env": {"UV_PROJECT_ENVIRONMENT": "fake-venv"}},
        )
    ]
    assert session.calls == [(("cz", "bump", "--dry-run", "--yes", "--increment", "MINOR"), {})]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_doctor_checks_strictly_ambient_tools_without_uvx(
    rendered_release_noxfile: ModuleType,
    robust_demo__add_rust_extension: bool,
) -> None:
    session = _RecordingNoxSession([])
    func = _session_function(rendered_release_noxfile, "doctor")

    func(session)

    executables = [call[0][0] for call in session.calls]
    expected = ["uv", "git", "cargo", "rustc"] if robust_demo__add_rust_extension else ["uv", "git"]
    assert getattr(func, "python", None) is False
    assert session.install_calls == []
    assert executables == expected


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_noxfile_avoids_uv_run(robust_demo: Path) -> None:
    noxfile_source = (robust_demo / "noxfile.py").read_text(encoding="utf-8")

    assert '"uv", "run"' not in noxfile_source
    assert "uv run" not in noxfile_source


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    ("robust_demo__add_rust_extension", "robust_demo__publish_rust_package"),
    [(False, False), (True, True)],
    indirect=True,
    ids=["pure-python", "maturin-public"],
)
def test_noxfile_tag_selection_and_default_sessions(
    robust_demo: Path,
    robust_demo__add_rust_extension: bool,
) -> None:
    noxfile = robust_demo / "noxfile.py"

    default_sessions = _list_nox_sessions(noxfile)
    default_names = {str(entry["name"]) for entry in default_sessions}
    expected_defaults = {"lint-python", "typecheck-python", "test-python", "coverage"}
    if robust_demo__add_rust_extension:
        expected_defaults |= {"lint-rust", "typecheck-rust", "test-rust"}
    assert default_names == expected_defaults

    test_and_coverage = [str(entry["name"]) for entry in _list_nox_sessions(noxfile, "-t", "test", "coverage")]
    assert "test-python" in test_and_coverage
    assert "coverage" in test_and_coverage
    assert ("test-rust" in test_and_coverage) is robust_demo__add_rust_extension

    quality_names = {str(entry["name"]) for entry in _list_nox_sessions(noxfile, "-t", "quality")}
    expected_quality = {"lint-python", "typecheck-python"}
    if robust_demo__add_rust_extension:
        expected_quality |= {"lint-rust", "typecheck-rust"}
    assert quality_names == expected_quality

    build_names = {str(entry["name"]) for entry in _list_nox_sessions(noxfile, "-t", "build")}
    expected_build = {"build-docs", "build-container", "build-python"}
    if robust_demo__add_rust_extension:
        expected_build.add("build-rust")
    assert build_names == expected_build

    release_names = {str(entry["name"]) for entry in _list_nox_sessions(noxfile, "-t", "release")}
    expected_release = {
        "release-preview",
        "release-prepare",
        "release-check",
        "release-tag",
        "release-notes",
        "build-python-sdist",
        "build-python-wheel",
        "release-bundle",
        "publish-python",
    }
    if robust_demo__add_rust_extension:
        expected_release |= {"package-rust", "check-rust-semver", "publish-rust"}
    assert release_names == expected_release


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
def test_pyproject_and_pyright_configuration_stay_lean(robust_demo: Path) -> None:
    pyproject = load_toml(robust_demo / "pyproject.toml")
    pyright = json.loads((robust_demo / "pyrightconfig.json").read_text(encoding="utf-8"))
    groups = pyproject["dependency-groups"]

    assert (
        any(str(dep).startswith("nox") for dep in groups["automation"]),
        {"include-group": "automation"} in groups["dev"],
        any(isinstance(dep, str) and dep.startswith("typer") for dep in groups["dev"]),
        pyproject["tool"]["pytest"]["ini_options"]["testpaths"],
        pyright["include"],
    ) == (True, True, False, ["tests"], ["src", "tests"])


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
@pytest.mark.parametrize(
    ("posargs", "expected_path", "expected_remaining"),
    [
        (["-k", "smoke"], None, ["-k", "smoke"]),
        (["--report-dir", "reports/py314", "-k", "smoke"], Path("reports/py314"), ["-k", "smoke"]),
        (["--report-dir=reports/py314", "-q"], Path("reports/py314"), ["-q"]),
        (["--report", "other-tool-value"], None, ["--report", "other-tool-value"]),
    ],
    ids=["absent", "separate-value", "equals-value", "prefix-not-hijacked"],
)
def test__parse_optional_path_extracts_exact_option_only(
    rendered_release_noxfile: ModuleType,
    posargs: list[str],
    expected_path: Path | None,
    expected_remaining: list[str],
) -> None:
    helper = cast("_ParseOptionalPath", rendered_release_noxfile._parse_optional_path)
    session = _RecordingNoxSession(posargs)

    assert helper(session, "--report-dir") == (expected_path, expected_remaining)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    "posargs",
    [
        ["--report-dir"],
        ["--report-dir", ""],
        ["--report-dir", "   "],
        ["--report-dir="],
    ],
    ids=["missing-value", "empty-string", "whitespace-only", "equals-empty"],
)
def test__parse_optional_path_rejects_missing_or_blank_value(
    rendered_release_noxfile: ModuleType,
    posargs: list[str],
) -> None:
    helper = cast("_ParseOptionalPath", rendered_release_noxfile._parse_optional_path)
    session = _RecordingNoxSession(posargs)

    with pytest.raises(_SessionError, match="--report-dir"):
        _ = helper(session, "--report-dir")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_nox_test_python_parses_report_dir_and_forwards_pytest_args(
    rendered_release_noxfile: ModuleType,
    tmp_path: Path,
) -> None:
    custom_report_dir = tmp_path / "custom-reports"
    session = _RecordingNoxSession(["--report-dir", str(custom_report_dir), "-k", "smoke"])

    _session_function(rendered_release_noxfile, "test_python")(session)

    pytest_call = session.calls[-1][0]
    assert pytest_call[0] == "pytest"
    assert f"--junitxml={custom_report_dir / 'junit.xml'}" in pytest_call
    assert pytest_call[-2:] == ("-k", "smoke")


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
def test_nox_coverage_errors_when_no_coverage_data_exists(
    rendered_release_noxfile: ModuleType,
    tmp_path: Path,
) -> None:
    empty_dir = tmp_path / "empty-results"
    empty_dir.mkdir()
    session = _RecordingNoxSession(["--data-dir", str(empty_dir)])

    with pytest.raises(_SessionError, match=r"No coverage\.data files found"):
        _session_function(rendered_release_noxfile, "coverage")(session)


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
def test_nox_audit_python_uses_isolated_cache_dir_by_default(rendered_release_noxfile: ModuleType) -> None:
    session = _RecordingNoxSession([])

    _session_function(rendered_release_noxfile, "audit_python")(session)

    pip_audit_call = session.calls[-1][0]
    cache_index = pip_audit_call.index("--cache-dir")
    assert pip_audit_call.count("--cache-dir") == 1
    assert isinstance(pip_audit_call[cache_index + 1], Path)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_nox_audit_python_respects_custom_cache_dir(rendered_release_noxfile: ModuleType) -> None:
    session = _RecordingNoxSession(["--cache-dir", "custom-cache"])

    _session_function(rendered_release_noxfile, "audit_python")(session)

    pip_audit_call = session.calls[-1][0]
    cache_index = pip_audit_call.index("--cache-dir")
    assert pip_audit_call.count("--cache-dir") == 1
    assert pip_audit_call[cache_index : cache_index + 2] == ("--cache-dir", Path("custom-cache"))


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_nox_build_docs_respects_custom_out_dir(
    robust_demo: Path,
    rendered_release_noxfile: ModuleType,
    tmp_path: Path,
) -> None:
    custom_out_dir = tmp_path / "custom-docs" / "html"
    session = _RecordingNoxSession(["--out-dir", str(custom_out_dir), "-q"])

    _session_function(rendered_release_noxfile, "build_docs")(session)

    assert session.calls == [
        (("sphinx-build", "-b", "html", robust_demo.resolve() / "docs", custom_out_dir, "-E", "-W", "-q"), {})
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_nox_build_container_skips_when_dockerfile_absent(rendered_release_noxfile: ModuleType) -> None:
    session = _RecordingNoxSession([])

    with pytest.raises(_SessionSkippedError, match="Dockerfile"):
        _session_function(rendered_release_noxfile, "build_container")(session)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_nox_build_container_uses_podman_without_probing_missing_docker(
    robust_demo: Path,
    rendered_release_noxfile: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = (robust_demo / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    monkeypatch.setattr(
        rendered_release_noxfile.shutil,
        "which",
        lambda name: "/usr/bin/podman" if name == "podman" else None,
    )
    session = _RecordingNoxSession([])

    _session_function(rendered_release_noxfile, "build_container")(session)

    assert [call[0][0] for call in session.calls] == ["podman", "podman"]
    assert session.calls[0][0] == ("podman", "info")
    assert session.calls[1][0][:3] == ("podman", "build", robust_demo.resolve())


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_nox_build_container_skips_when_no_container_cli_is_available(
    robust_demo: Path,
    rendered_release_noxfile: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = (robust_demo / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    monkeypatch.setattr(rendered_release_noxfile.shutil, "which", lambda _name: None)
    session = _RecordingNoxSession([])

    with pytest.raises(_SessionSkippedError, match="Docker nor Podman"):
        _session_function(rendered_release_noxfile, "build_container")(session)
    assert session.calls == []
