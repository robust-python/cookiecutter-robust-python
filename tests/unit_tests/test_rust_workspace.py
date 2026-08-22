import ast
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


class _Pyo3TestEnvironment(Protocol):
    def __call__(
        self,
        python_executable: str,
        python_base_prefix: str,
        current_path: str,
        *,
        is_windows: bool,
    ) -> dict[str, str]: ...


class _SessionPythonValue(Protocol):
    def __call__(self, session: object, expression: str) -> str: ...


class _TestsRust(Protocol):
    def __call__(self, session: object) -> None: ...


class _SessionRunResult:
    def __init__(self, value: object) -> None:
        self.value: object = value
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def run(self, *args: object, **kwargs: object) -> object:
        self.calls.append((args, kwargs))
        return self.value


class _RecordingSession:
    def __init__(self, current_path: str) -> None:
        self.env: dict[str, str] = {"PATH": current_path}
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def run(self, *args: object, **kwargs: object) -> str | None:
        self.calls.append((args, kwargs))
        if args == ("python", "-c", "import sys; print(sys.executable)"):
            return "python-executable\n"
        if args == ("python", "-c", "import sys; print(sys.base_prefix)"):
            return "python-base-prefix\n"
        return None


@pytest.fixture
def rendered_noxfile_module(robust_demo: Path) -> Iterator[ModuleType]:
    module_name = "_rendered_noxfile_for_rust_workspace_tests"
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


def _nox_function(noxfile: Path, name: str) -> ast.FunctionDef:
    module = ast.parse(noxfile.read_text(encoding="utf-8"))
    for statement in module.body:
        if isinstance(statement, ast.FunctionDef) and statement.name == name:
            return statement
    raise AssertionError(f"Rendered noxfile does not define {name}")


def _session_run_calls(function: ast.FunctionDef) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "session"
        and node.func.attr == "run"
    ]


def _literal_string(node: ast.expr) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _record_tests_rust(rendered_noxfile_module: ModuleType, current_path: str) -> _RecordingSession:
    tests_rust_object = getattr(rendered_noxfile_module, "tests_rust", None)
    assert callable(tests_rust_object)
    tests_rust = cast("_TestsRust", tests_rust_object)
    session = _RecordingSession(current_path)
    tests_rust(session)
    return session


def _session_python_value_helper(rendered_noxfile_module: ModuleType) -> _SessionPythonValue:
    helper_object = getattr(rendered_noxfile_module, "_session_python_value", None)
    assert callable(helper_object)
    return cast("_SessionPythonValue", helper_object)


def _pyo3_test_environment_helper(rendered_noxfile_module: ModuleType) -> _Pyo3TestEnvironment:
    helper_object = getattr(rendered_noxfile_module, "_pyo3_test_environment", None)
    assert callable(helper_object)
    return cast("_Pyo3TestEnvironment", helper_object)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_python_project_does_not_render_rust_test_helpers(robust_demo: Path) -> None:
    module = ast.parse((robust_demo / "noxfile.py").read_text(encoding="utf-8"))
    rendered_functions = {statement.name for statement in module.body if isinstance(statement, ast.FunctionDef)}

    assert rendered_functions.isdisjoint({"_session_python_value", "_pyo3_test_environment"})


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_python_project_does_not_render_build_rust_session(robust_demo: Path) -> None:
    module = ast.parse((robust_demo / "noxfile.py").read_text(encoding="utf-8"))
    rendered_functions = {statement.name for statement in module.body if isinstance(statement, ast.FunctionDef)}

    assert "build_rust" not in rendered_functions


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_workspace_members(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/Cargo.toml")

    assert manifest["workspace"]["members"] == ["core", "python"]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_workspace_version(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/Cargo.toml")

    assert manifest["workspace"]["package"]["version"] == "0.0.0"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_version", ["1.85"], indirect=True)
def test_rust_workspace_msrv(robust_demo: Path) -> None:
    workspace = toml.load(robust_demo / "rust/Cargo.toml")
    core = toml.load(robust_demo / "rust/core/Cargo.toml")
    binding = toml.load(robust_demo / "rust/python/Cargo.toml")

    assert (
        workspace["workspace"]["package"]["rust-version"],
        core["package"]["rust-version"]["workspace"],
        binding["package"]["rust-version"]["workspace"],
    ) == ("1.85", True, True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_core_name_mapping(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/core/Cargo.toml")

    assert (manifest["package"]["name"], manifest["lib"]["name"]) == (
        "robust-python-demo-maturin-core",
        "robust_python_demo_maturin_core",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_python_binding_name_mapping(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/python/Cargo.toml")
    pyproject = toml.load(robust_demo / "pyproject.toml")

    assert (
        manifest["package"]["name"],
        manifest["lib"]["name"],
        pyproject["tool"]["maturin"]["module-name"],
    ) == (
        "robust-python-demo-maturin-python",
        "_native",
        "robust_python_demo_maturin._native",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_python_binding_has_typed_private_facade(robust_demo: Path) -> None:
    package = robust_demo / "src/robust_python_demo_maturin"

    assert (
        (package / "py.typed").is_file(),
        (package / "_native.pyi").read_text(encoding="utf-8"),
        "from ._native import sum_as_string" in (package / "__init__.py").read_text(encoding="utf-8"),
    ) == (True, "def sum_as_string(a: int, b: int) -> str: ...\n", True)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_python_project_removes_native_stub(robust_demo: Path) -> None:
    package = robust_demo / "src/robust_python_demo_python"

    assert not (package / "_native.pyi").exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_project_classifiers_describe_typing_and_rust(
    robust_demo: Path,
    robust_demo__add_rust_extension: bool,
) -> None:
    classifiers = set(toml.load(robust_demo / "pyproject.toml")["project"]["classifiers"])

    assert (
        "Typing :: Typed" in classifiers,
        "Programming Language :: Rust" in classifiers,
    ) == (True, robust_demo__add_rust_extension)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_python_binding_test_harness_is_enabled(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/python/Cargo.toml")

    assert "test" not in manifest["lib"]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_python_binding_is_cdylib_only(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/python/Cargo.toml")

    assert manifest["lib"]["crate-type"] == ["cdylib"]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
def test_rust_core_publish_flag(robust_demo: Path, robust_demo__publish_rust_package: bool) -> None:
    manifest = toml.load(robust_demo / "rust/core/Cargo.toml")

    assert manifest["package"]["publish"] is robust_demo__publish_rust_package


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
def test_rust_semver_session_matches_core_publication(
    robust_demo: Path,
    robust_demo__publish_rust_package: bool,
) -> None:
    module = ast.parse((robust_demo / "noxfile.py").read_text(encoding="utf-8"))
    functions = {statement.name: statement for statement in module.body if isinstance(statement, ast.FunctionDef)}

    assert {"_check_rust_semver", "check_rust_semver"}.issubset(functions) is robust_demo__publish_rust_package
    validate_calls = {
        node.func.id
        for node in ast.walk(functions["validate_release"])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert ("_check_rust_semver" in validate_calls) is robust_demo__publish_rust_package


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_rust_semver_session_delegates_to_release_tool(robust_demo: Path) -> None:
    helper = _nox_function(robust_demo / "noxfile.py", "_check_rust_semver")
    calls = _session_run_calls(helper)

    assert (
        tuple(_literal_string(argument) for argument in calls[0].args[:4]),
        tuple(_literal_string(argument) for argument in calls[1].args[:1]),
        "check_rust_semver.py" in ast.unparse(calls[1]),
    ) == (
        ("cargo", "install", "cargo-semver-checks", "--locked"),
        ("python",),
        True,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_python_abi", ["abi3", "cpython"], indirect=True)
def test_rust_python_abi_features(robust_demo: Path, robust_demo__rust_python_abi: str) -> None:
    manifest = toml.load(robust_demo / "rust/python/Cargo.toml")
    pyo3_dependency = cast("dict[str, object]", manifest["dependencies"]["pyo3"])
    expected: dict[str, object] = (
        {"version": "0.29", "features": ["abi3-py310"]}
        if robust_demo__rust_python_abi == "abi3"
        else {"version": "0.29"}
    )

    assert pyo3_dependency == expected


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_python_binding_test_dependency_initializes_python(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/python/Cargo.toml")
    dev_dependencies = cast("dict[str, dict[str, object]]", manifest.get("dev-dependencies", {}))

    assert dev_dependencies.get("pyo3") == {
        "version": "0.29",
        "features": ["auto-initialize"],
    }


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_maturin_version_supports_scoped_extension_module_configuration(robust_demo: Path) -> None:
    pyproject = toml.load(robust_demo / "pyproject.toml")
    dev_requirements = cast("list[str]", pyproject["dependency-groups"]["dev"])
    maturin_requirements = {
        "build-system": pyproject["build-system"]["requires"],
        "dependency-groups.dev": [requirement for requirement in dev_requirements if requirement.startswith("maturin")],
    }

    assert maturin_requirements == {
        "build-system": ["maturin>=1.9.4,<2.0"],
        "dependency-groups.dev": ["maturin[zig]>=1.9.4,<2.0"],
    }


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_tests_rust_uses_default_project_python(rendered_noxfile_module: ModuleType) -> None:
    tests_rust_object = getattr(rendered_noxfile_module, "tests_rust", None)
    default_python: object = getattr(rendered_noxfile_module, "DEFAULT_PYTHON_VERSION", None)

    assert getattr(tests_rust_object, "python", None) == default_python


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_tests_rust_runs_core_without_python_environment(
    robust_demo: Path,
    rendered_noxfile_module: ModuleType,
) -> None:
    session = _record_tests_rust(rendered_noxfile_module, "existing-path")

    assert session.calls[0] == (
        (
            "cargo",
            "test",
            "--locked",
            "--all-features",
            "--manifest-path",
            robust_demo / "rust/core/Cargo.toml",
        ),
        {"external": True},
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_tests_rust_resolves_python_values_from_session(rendered_noxfile_module: ModuleType) -> None:
    session = _record_tests_rust(rendered_noxfile_module, "existing-path")

    assert session.calls[1:3] == [
        (
            ("python", "-c", "import sys; print(sys.executable)"),
            {"silent": True},
        ),
        (
            ("python", "-c", "import sys; print(sys.base_prefix)"),
            {"silent": True},
        ),
    ]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_tests_rust_runs_binding_with_python_environment(
    robust_demo: Path,
    rendered_noxfile_module: ModuleType,
) -> None:
    current_path = os.pathsep.join(("existing-first", "existing-second"))
    session = _record_tests_rust(rendered_noxfile_module, current_path)
    binding_environment = {"PYO3_PYTHON": "python-executable"}
    if os.name == "nt":
        binding_environment["PATH"] = os.pathsep.join(("python-base-prefix", current_path))

    assert session.calls[3] == (
        (
            "cargo",
            "test",
            "--locked",
            "--all-features",
            "--manifest-path",
            robust_demo / "rust/python/Cargo.toml",
        ),
        {"env": binding_environment, "external": True},
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_build_rust_builds_only_core_manifest(robust_demo: Path) -> None:
    function = _nox_function(robust_demo / "noxfile.py", "build_rust")
    cargo_calls = [
        call
        for call in _session_run_calls(function)
        if len(call.args) >= 3 and _literal_string(call.args[0]) == "cargo" and _literal_string(call.args[1]) == "build"
    ]
    call = cargo_calls[0] if len(cargo_calls) == 1 else None
    manifest_expression: str | None = None
    command_prefix: tuple[str | None, ...] | None = None
    if call is not None:
        command_prefix = tuple(_literal_string(argument) for argument in call.args[:3])
        manifest_flag_index = next(
            (index for index, argument in enumerate(call.args) if _literal_string(argument) == "--manifest-path"),
            None,
        )
        if manifest_flag_index is not None and manifest_flag_index + 1 < len(call.args):
            manifest_expression = ast.unparse(call.args[manifest_flag_index + 1])

    assert (command_prefix, manifest_expression) == (
        ("cargo", "build", "--locked"),
        "RUST_CORE_MANIFEST",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_lint_rust_covers_locked_workspace_targets(robust_demo: Path) -> None:
    function = _nox_function(robust_demo / "noxfile.py", "lint_rust")
    cargo_call = next(call for call in _session_run_calls(function) if _literal_string(call.args[0]) == "cargo")
    literal_arguments = {_literal_string(argument) for argument in cargo_call.args}

    assert {"clippy", "--locked", "--workspace", "--all-targets", "--all-features"} <= literal_arguments


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_tests_rust_msrv_uses_declared_toolchain(robust_demo: Path) -> None:
    function = _nox_function(robust_demo / "noxfile.py", "tests_rust_msrv")
    calls = _session_run_calls(function)

    assert ast.unparse(calls[-1]) == (
        "session.run('rustup', 'run', RUST_VERSION, 'cargo', 'test', '--locked', '--all-features', '--manifest-path', RUST_MANIFEST, env=_pyo3_test_environment(python_executable, python_base_prefix, session.env.get('PATH', os.environ.get('PATH', '')), is_windows=os.name == 'nt'), external=True)"
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test__session_python_value_with_valid_output(rendered_noxfile_module: ModuleType) -> None:
    helper = _session_python_value_helper(rendered_noxfile_module)
    session = _SessionRunResult(" python-executable\r\n")

    assert (helper(session, "sys.executable"), session.calls) == (
        "python-executable",
        [
            (
                ("python", "-c", "import sys; print(sys.executable)"),
                {"silent": True},
            )
        ],
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test__session_python_value_with_missing_output(rendered_noxfile_module: ModuleType) -> None:
    helper = _session_python_value_helper(rendered_noxfile_module)

    with pytest.raises(RuntimeError) as error:
        _ = helper(_SessionRunResult(None), "sys.executable")

    assert "sys.executable" in str(error.value)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test__session_python_value_with_blank_output(rendered_noxfile_module: ModuleType) -> None:
    helper = _session_python_value_helper(rendered_noxfile_module)

    with pytest.raises(RuntimeError) as error:
        _ = helper(_SessionRunResult(" \r\n"), "sys.base_prefix")

    assert "sys.base_prefix" in str(error.value)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test__pyo3_test_environment_with_non_windows(rendered_noxfile_module: ModuleType) -> None:
    helper = _pyo3_test_environment_helper(rendered_noxfile_module)

    assert helper(
        "python-executable",
        "python-base-prefix",
        "existing-path",
        is_windows=False,
    ) == {"PYO3_PYTHON": "python-executable"}


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test__pyo3_test_environment_with_windows_path(rendered_noxfile_module: ModuleType) -> None:
    helper = _pyo3_test_environment_helper(rendered_noxfile_module)
    current_path = os.pathsep.join(("existing-first", "existing-second"))

    assert helper(
        "python-executable",
        "python-base-prefix",
        current_path,
        is_windows=True,
    ) == {
        "PYO3_PYTHON": "python-executable",
        "PATH": os.pathsep.join(("python-base-prefix", current_path)),
    }


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test__pyo3_test_environment_with_empty_windows_path(rendered_noxfile_module: ModuleType) -> None:
    helper = _pyo3_test_environment_helper(rendered_noxfile_module)

    assert helper(
        "python-executable",
        "python-base-prefix",
        "",
        is_windows=True,
    ) == {
        "PYO3_PYTHON": "python-executable",
        "PATH": "python-base-prefix",
    }


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_python_binding_unit_test_calls_registered_function(robust_demo: Path) -> None:
    source = (robust_demo / "rust/python/src/lib.rs").read_text(encoding="utf-8")
    expected_markers = {
        "#[cfg(test)]",
        "#[test]",
        "Python::attach",
        'PyModule::new(python, "_native")',
        "_native(&module)",
        '.getattr("sum_as_string")',
        ".call1(",
    }

    assert {marker for marker in expected_markers if marker not in source} == set()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_project_name", ["acme-engine-core"], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_package_name", ["acme_engine_core"], indirect=True)
def test_rust_workspace_custom_name_dependency(robust_demo: Path) -> None:
    binding_manifest = toml.load(robust_demo / "rust/python/Cargo.toml")

    assert binding_manifest["dependencies"]["acme_engine_core"] == {
        "package": "acme-engine-core",
        "path": "../core",
    }
