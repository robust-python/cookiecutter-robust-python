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


_PORTABLE_RELEASE_FUNCTIONS = {
    "prepare_release",
    "validate_release",
    "validate_release_tag",
    "build_release",
    "smoke_test_release",
    "validate_release_sdist",
    "release_notes",
    "publish_python",
}
_REMOVED_RELEASE_FUNCTIONS = {
    "finalize_release",
    "open_release_backmerge",
    "inspect_crate_state",
    "verify_registry_artifacts",
}


class _ValidateReleaseTag(Protocol):
    def __call__(self, session: object) -> None: ...


class _ReleaseSession:
    def __init__(self, tag: str, project_version: object, tag_type: object) -> None:
        self.posargs: list[str] = [tag]
        self.project_version: object = project_version
        self.tag_type: object = tag_type
        self.calls: list[tuple[object, ...]] = []

    def run(self, *arguments: object, **_options: object) -> object:
        self.calls.append(arguments)
        if arguments[:5] == ("uv", "run", "--locked", "cz", "version"):
            return self.project_version
        if arguments[:3] == ("git", "cat-file", "-t"):
            return self.tag_type
        if arguments[:3] == ("git", "merge-base", "--is-ancestor"):
            return None
        raise AssertionError(f"Unexpected command: {arguments!r}")

    def error(self, message: str) -> None:
        raise RuntimeError(message)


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


def _rendered_function_names(robust_demo: Path) -> set[str]:
    module = ast.parse((robust_demo / "noxfile.py").read_text(encoding="utf-8"))
    return {statement.name for statement in module.body if isinstance(statement, ast.FunctionDef)}


def _rendered_function(robust_demo: Path, name: str) -> ast.FunctionDef:
    module = ast.parse((robust_demo / "noxfile.py").read_text(encoding="utf-8"))
    return next(
        statement for statement in module.body if isinstance(statement, ast.FunctionDef) and statement.name == name
    )


def _validate_release_tag_function(module: ModuleType) -> _ValidateReleaseTag:
    function = getattr(module, "validate_release_tag", None)
    assert callable(function)
    return cast("_ValidateReleaseTag", function)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_portable_release_sessions_render_for_python_and_maturin(robust_demo: Path) -> None:
    assert _rendered_function_names(robust_demo) >= _PORTABLE_RELEASE_FUNCTIONS


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_removed_release_state_machine_does_not_render(robust_demo: Path) -> None:
    assert _rendered_function_names(robust_demo).isdisjoint(_REMOVED_RELEASE_FUNCTIONS)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_generated_project_has_no_monolithic_release_script(robust_demo: Path) -> None:
    assert not (robust_demo / "scripts/release.py").exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_commitizen_owns_version_and_incremental_changelog(robust_demo: Path) -> None:
    config = toml.load(robust_demo / ".cz.toml")["tool"]["commitizen"]

    assert {
        "version_provider": config["version_provider"],
        "version_scheme": config["version_scheme"],
        "update_changelog_on_bump": config["update_changelog_on_bump"],
        "changelog_incremental": config.get("changelog_incremental"),
        "tag_format": config["tag_format"],
    } == {
        "version_provider": "uv",
        "version_scheme": "semver2",
        "update_changelog_on_bump": True,
        "changelog_incremental": None,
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
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
def test_rust_release_validation_packages_and_rehearses_public_crate(
    robust_demo: Path,
    robust_demo__publish_rust_package: bool,
) -> None:
    validation = ast.unparse(_rendered_function(robust_demo, "validate_release"))

    assert "session.run('cargo', 'package', '--locked'" in validation
    assert ("session.run('cargo', 'publish', '--dry-run'" in validation) is robust_demo__publish_rust_package


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_validate_release_tag_accepts_matching_annotated_tag(
    rendered_release_noxfile: ModuleType,
) -> None:
    session = _ReleaseSession("v1.2.3", "1.2.3\n", "tag\n")

    _validate_release_tag_function(rendered_release_noxfile)(session)

    assert session.calls[-1] == (
        "git",
        "merge-base",
        "--is-ancestor",
        "refs/tags/v1.2.3^0",
        "origin/main",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("tag", "tag_type"),
    [("v1.2.4", "tag\n"), ("v1.2.3", "commit\n")],
    ids=["version-mismatch", "lightweight-tag"],
)
def test_validate_release_tag_rejects_invalid_release_authority(
    rendered_release_noxfile: ModuleType,
    tag: str,
    tag_type: str,
) -> None:
    session = _ReleaseSession(tag, "1.2.3\n", tag_type)

    with pytest.raises(RuntimeError):
        _validate_release_tag_function(rendered_release_noxfile)(session)


class _CommandSession:
    def __init__(self, posargs: list[str], responses: list[object]) -> None:
        self.posargs: list[str] = posargs
        self.responses: list[object] = responses
        self.calls: list[tuple[object, ...]] = []

    def run(self, *arguments: object, **_options: object) -> object:
        self.calls.append(arguments)
        return self.responses.pop(0) if self.responses else None

    def error(self, message: str) -> None:
        raise RuntimeError(message)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize("heading_count", [0, 2])
def test_validate_release_requires_exactly_one_changelog_heading(
    rendered_release_noxfile: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    heading_count: int,
) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    heading = "## v1.2.3 (2026-08-21)"
    changelog.write_text("\n".join([heading] * heading_count), encoding="utf-8")
    monkeypatch.setattr(rendered_release_noxfile, "CHANGELOG_PATH", changelog)
    session = _CommandSession([], ["1.2.3\n"])

    with pytest.raises(RuntimeError):
        rendered_release_noxfile.validate_release(session)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_validate_release_accepts_one_changelog_heading(
    rendered_release_noxfile: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## v1.2.3 (2026-08-21)\n", encoding="utf-8")
    monkeypatch.setattr(rendered_release_noxfile, "CHANGELOG_PATH", changelog)
    session = _CommandSession([], ["1.2.3\n", None])

    rendered_release_noxfile.validate_release(session)

    assert session.calls[-1] == ("uv", "lock", "--check")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_release_notes_uses_complete_commitizen_section(
    rendered_release_noxfile: ModuleType,
    tmp_path: Path,
) -> None:
    output = tmp_path / "release-notes.md"
    session = _CommandSession(["v1.2.3", str(output)], ["1.2.3\n", "## v1.2.3\n\nNotes\n"])

    rendered_release_noxfile.release_notes(session)

    changelog_call = session.calls[-1]
    assert ("--incremental" not in changelog_call, output.read_text(encoding="utf-8")) == (
        True,
        "## v1.2.3\n\nNotes\n",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize("artifact_name", ["existing-1.0.0-py3-none-any.whl", "existing-1.0.0.tar.gz"])
def test_build_release_rejects_existing_distribution_artifact(
    rendered_release_noxfile: ModuleType,
    tmp_path: Path,
    artifact_name: str,
) -> None:
    output = tmp_path / "dist"
    output.mkdir()
    artifact = output / artifact_name
    artifact.write_bytes(b"existing")
    session = _CommandSession(["--out-dir", str(output)], [])

    with pytest.raises(RuntimeError):
        rendered_release_noxfile.build_release(session)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_prepare_release_refreshes_cargo_lock_without_dependency_updates(robust_demo: Path) -> None:
    module = ast.parse((robust_demo / "noxfile.py").read_text(encoding="utf-8"))
    prepare = next(
        statement
        for statement in module.body
        if isinstance(statement, ast.FunctionDef) and statement.name == "prepare_release"
    )
    commands = [
        tuple(argument.value for argument in call.args if isinstance(argument, ast.Constant))
        for call in ast.walk(prepare)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "run"
    ]

    assert (
        any(command[:2] == ("cargo", "check") for command in commands),
        all("update" not in command for command in commands),
    ) == (
        True,
        True,
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize(
    ("target", "uses_zig_manylinux"),
    [
        ("x86_64-unknown-linux-gnu", True),
        ("aarch64-unknown-linux-gnu", True),
        ("x86_64-apple-darwin", False),
        ("aarch64-apple-darwin", False),
        ("x86_64-pc-windows-msvc", False),
    ],
)
def test__build_release_cell_uses_zig_manylinux_only_for_linux(
    rendered_release_noxfile: ModuleType,
    tmp_path: Path,
    target: str,
    uses_zig_manylinux: bool,
) -> None:
    session = _CommandSession([], [])

    rendered_release_noxfile._build_release_cell(
        session,
        "wheel",
        tmp_path / "dist",
        target,
        "python-executable",
    )
    command = session.calls[0]

    assert (
        "--zig" in command,
        "--manylinux" in command and "2014" in command,
    ) == (uses_zig_manylinux, uses_zig_manylinux)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("kind", ["wheel", "all"])
@pytest.mark.parametrize("target", [None, "riscv64-unknown-linux-gnu"])
def test__build_release_cell_rejects_missing_or_unsupported_wheel_target(
    rendered_release_noxfile: ModuleType,
    tmp_path: Path,
    kind: str,
    target: str | None,
) -> None:
    session = _CommandSession([], [])

    with pytest.raises(RuntimeError):
        rendered_release_noxfile._build_release_cell(
            session,
            kind,
            tmp_path / "dist",
            target,
            "python-executable",
        )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_publish_python_requires_explicit_artifacts(rendered_release_noxfile: ModuleType) -> None:
    session = _CommandSession([], [])

    with pytest.raises(SystemExit):
        rendered_release_noxfile.publish_python(session)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_publish_python_uses_only_explicit_artifacts(
    rendered_release_noxfile: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    selected = tmp_path / "selected-1.2.3-py3-none-any.whl"
    selected.write_bytes(b"selected")
    stale_dist = tmp_path / "dist"
    stale_dist.mkdir()
    stale = stale_dist / "stale-0.9.0.tar.gz"
    stale.write_bytes(b"stale")
    monkeypatch.chdir(tmp_path)
    session = _CommandSession([str(selected)], [])

    rendered_release_noxfile.publish_python(session)

    assert (
        all(selected.resolve() in call for call in session.calls),
        all(stale.resolve() not in call for call in session.calls),
        session.calls[-1][:4],
    ) == (True, True, ("uv", "publish", "--trusted-publishing", "automatic"))
