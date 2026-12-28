import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest


def _load_artifacts_script(project_dir: Path, suffix: str) -> ModuleType:
    script = project_dir / "scripts" / "release-artifacts.py"
    spec = importlib.util.spec_from_file_location(f"_rendered_release_artifacts_{suffix}", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stub_tool(name: str) -> str:
    return name


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_pure_python_artifacts_script_disables_rust_target_via_constant(
    robust_demo: Path,
    tmp_path: Path,
) -> None:
    module = _load_artifacts_script(robust_demo, "pure_disables_rust")

    assert module.ADD_RUST_EXTENSION is False
    with pytest.raises(module.ArtifactError, match="only supported for Rust extension projects"):
        _ = module.build_wheel(tmp_path / "wheels", target="x86_64-unknown-linux-gnu")
    with pytest.raises(SystemExit) as exc_info:
        _ = module._build_parser().parse_args(["build-wheel", "--target", "x86_64-unknown-linux-gnu"])
    assert exc_info.value.code == 2


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test__tool_resolves_venv_binary_and_refuses_escape_from_active_venv(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "tool_venv")
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    fake_py = venv_bin / "python"
    _ = fake_py.write_text("", encoding="utf-8")
    fake_twine = venv_bin / ("twine.exe" if sys.platform == "win32" else "twine")
    _ = fake_twine.write_text("", encoding="utf-8")
    fake_twine.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(fake_py))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path / "base"))

    assert module._tool("twine") == str(fake_twine.absolute())
    with pytest.raises(module.ArtifactError, match="not found in active virtual environment"):
        _ = module._tool("missing-dev-tool")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_smoke_test_artifact_uses_isolated_uv_run_outside_checkout(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    robust_demo__add_rust_extension: bool,
) -> None:
    module = _load_artifacts_script(robust_demo, f"smoke_{robust_demo__add_rust_extension}")
    artifact = tmp_path / f"{module.PACKAGE_NAME}-1.2.3-py3-none-any.whl"
    _ = artifact.write_bytes(b"wheel")
    recorded: list[tuple[tuple[object, ...], Path | None]] = []

    def fake_run(*command: object, capture: bool = False, cwd: Path | None = None) -> str:
        del capture
        recorded.append((command, cwd))
        return ""

    monkeypatch.setattr(module, "_run", fake_run)

    module.smoke_test_artifact(artifact, "3.14")

    assert len(recorded) == 1
    cmd, cwd = recorded[0]
    assert cmd[:4] == ("uv", "run", "--isolated", "--no-project")
    reinstall_idx = cmd.index("--reinstall-package")
    with_idx = cmd.index("--with")
    assert cmd[reinstall_idx : reinstall_idx + 2] == ("--reinstall-package", module.PROJECT_NAME)
    assert cmd[with_idx : with_idx + 2] == ("--with", artifact.resolve())
    assert cmd[-3:-1] == ("-I", "-c")
    assert ("._native" in str(cmd[-1])) is robust_demo__add_rust_extension
    assert cwd is not None
    assert cwd != module.REPO_ROOT


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_build_sdist_invokes_expected_builder_and_smoke_tests_on_min_python(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    robust_demo__add_rust_extension: bool,
) -> None:
    module = _load_artifacts_script(robust_demo, f"sdist_{robust_demo__add_rust_extension}")
    out_dir = tmp_path / "dist" / "sdist"
    calls: list[tuple[object, ...]] = []
    smoked: list[tuple[Path, str]] = []

    def fake_run(*command: object, capture: bool = False, cwd: Path | None = None) -> str:
        del capture, cwd
        calls.append(command)
        _ = (out_dir / f"{module.PACKAGE_NAME}-1.2.3.tar.gz").write_bytes(b"sdist")
        return ""

    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", fake_run)
    monkeypatch.setattr(module, "smoke_test_artifact", lambda artifact, py: smoked.append((artifact, py)))

    sdist = module.build_sdist(out_dir)

    assert sdist == out_dir / f"{module.PACKAGE_NAME}-1.2.3.tar.gz"
    assert smoked == [(sdist, module.MIN_PYTHON)]
    if robust_demo__add_rust_extension:
        assert calls[0] == ("maturin", "sdist", "--out", out_dir.resolve())
    else:
        assert calls[0] == ("uv", "build", "--sdist", "--out-dir", out_dir.resolve())


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_build_wheel_pure_python_builds_with_uv_and_smokes_build_python(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "wheel_pure")
    out_dir = tmp_path / "dist" / "wheels"
    calls: list[tuple[object, ...]] = []
    smoked: list[str] = []

    def fake_run(*command: object, capture: bool = False, cwd: Path | None = None) -> str:
        del capture, cwd
        calls.append(command)
        _ = (out_dir / f"{module.PACKAGE_NAME}-1.2.3-py3-none-any.whl").write_bytes(b"wheel")
        return ""

    monkeypatch.setattr(module, "_run", fake_run)
    monkeypatch.setattr(module, "smoke_test_artifact", lambda _artifact, py: smoked.append(py))

    _ = module.build_wheel(out_dir)

    assert calls == [("uv", "build", "--wheel", "--out-dir", out_dir.resolve(), "--python", module.MAX_PYTHON)]
    assert smoked == [module.MAX_PYTHON]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize(
    ("target", "platform_tag", "expects_manylinux"),
    [
        ("x86_64-unknown-linux-gnu", "manylinux_2_17_x86_64", True),
        ("aarch64-unknown-linux-gnu", "manylinux_2_17_aarch64", True),
        ("aarch64-apple-darwin", "macosx_11_0_arm64", False),
        ("x86_64-pc-windows-msvc", "win_amd64", False),
    ],
)
def test_build_wheel_maturin_uses_manylinux_only_for_linux_gnu_and_smokes_abi3_bounds(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    platform_tag: str,
    expects_manylinux: bool,
) -> None:
    module = _load_artifacts_script(robust_demo, f"wheel_{target}")
    out_dir = tmp_path / "dist" / "wheels"
    calls: list[tuple[object, ...]] = []
    smoked: list[str] = []

    def fake_run(*command: object, capture: bool = False, cwd: Path | None = None) -> str:
        del cwd
        calls.append(command)
        if capture and command[:3] == ("uv", "python", "find"):
            return "/fake/python\n"
        _ = (out_dir / f"{module.PACKAGE_NAME}-1.2.3-cp310-abi3-{platform_tag}.whl").write_bytes(b"wheel")
        return ""

    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", fake_run)
    monkeypatch.setattr(module, "smoke_test_artifact", lambda _artifact, py: smoked.append(py))

    _ = module.build_wheel(out_dir, target=target)

    maturin_call = calls[1]
    assert ("--zig" in maturin_call and "--manylinux" in maturin_call) is expects_manylinux
    assert ("--target", target) == maturin_call[maturin_call.index("--target") : maturin_call.index("--target") + 2]
    assert smoked == [module.MIN_PYTHON, module.MAX_PYTHON]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize(
    ("wheel_name", "target", "expected_error"),
    [
        ("pkg-1.2.3-cp312-cp312-win_amd64.whl", "x86_64-pc-windows-msvc", "unexpected ABI tag"),
        ("pkg-1.2.3-cp310-abi3-linux_x86_64.whl", "x86_64-unknown-linux-gnu", "missing a manylinux tag"),
    ],
    ids=["non-abi3", "missing-manylinux"],
)
def test_build_wheel_maturin_rejects_mismatched_abi_or_manylinux_tag(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    wheel_name: str,
    target: str,
    expected_error: str,
) -> None:
    module = _load_artifacts_script(robust_demo, "wheel_tag_err")
    out_dir = tmp_path / "dist" / "wheels"

    def fake_run(*command: object, capture: bool = False, cwd: Path | None = None) -> str:
        del cwd
        if capture and command[:3] == ("uv", "python", "find"):
            return "/fake/python\n"
        _ = (out_dir / wheel_name).write_bytes(b"wheel")
        return ""

    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", fake_run)

    with pytest.raises(module.ArtifactError, match=expected_error):
        _ = module.build_wheel(out_dir, target=target)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_python_abi", ["cpython"], indirect=True)
def test_build_wheel_cpython_smokes_only_build_python(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "wheel_cpython")
    out_dir = tmp_path / "dist" / "wheels"
    smoked: list[str] = []

    def fake_run(*command: object, capture: bool = False, cwd: Path | None = None) -> str:
        del cwd
        if capture and command[:3] == ("uv", "python", "find"):
            return "/fake/python\n"
        _ = (out_dir / f"{module.PACKAGE_NAME}-1.2.3-cp312-cp312-win_amd64.whl").write_bytes(b"wheel")
        return ""

    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", fake_run)
    monkeypatch.setattr(module, "smoke_test_artifact", lambda _artifact, py: smoked.append(py))

    _ = module.build_wheel(out_dir, python_request="3.12", target="x86_64-pc-windows-msvc")

    assert smoked == ["3.12"]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_build_python_rejects_shared_or_nonempty_output_dirs_before_building(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "build_pre")
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(module, "_run", lambda *cmd, **_kw: calls.append(cmd) or "")

    shared = tmp_path / "shared"
    with pytest.raises(module.ArtifactError, match="distinct"):
        _ = module.build_python(shared, shared)

    sdist_dir = tmp_path / "sdist"
    wheel_dir = tmp_path / "wheels"
    wheel_dir.mkdir()
    _ = (wheel_dir / "stray.txt").write_text("stray\n", encoding="utf-8")
    with pytest.raises(module.ArtifactError, match="already contains entries"):
        _ = module.build_python(sdist_dir, wheel_dir)

    assert calls == []
    assert not sdist_dir.exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_assemble_bundle_collects_nested_wheels_runs_twine_and_writes_sha256sums(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "bundle_ok")
    sdist_dir = tmp_path / "dist" / "sdist"
    sdist_dir.mkdir(parents=True)
    sdist_bytes = b"sdist-payload"
    sdist_name = f"{module.PACKAGE_NAME}-1.2.3rc1.tar.gz"
    _ = (sdist_dir / sdist_name).write_bytes(sdist_bytes)

    wheels_dir = tmp_path / "dist" / "wheels"
    linux_dir = wheels_dir / "linux-x64-abi3"
    win_dir = wheels_dir / "windows-x64-abi3"
    linux_dir.mkdir(parents=True)
    win_dir.mkdir(parents=True)
    linux_bytes = b"linux-wheel"
    win_bytes = b"win-wheel"
    linux_name = f"{module.PACKAGE_NAME}-1.2.3rc1-cp310-abi3-manylinux_2_17_x86_64.whl"
    win_name = f"{module.PACKAGE_NAME}-1.2.3rc1-cp310-abi3-win_amd64.whl"
    _ = (linux_dir / linux_name).write_bytes(linux_bytes)
    _ = (win_dir / win_name).write_bytes(win_bytes)

    twine_calls: list[tuple[object, ...]] = []

    def fake_run(*command: object, capture: bool = False, cwd: Path | None = None) -> str:
        del cwd
        if capture and "version" in command:
            return "1.2.3-rc.1\n"
        twine_calls.append(command)
        return ""

    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", fake_run)
    out_dir = tmp_path / "release-bundle"

    bundle_root = module.assemble_bundle(sdist_dir, wheels_dir, out_dir)

    assert len(twine_calls) == 1
    assert twine_calls[0][:3] == ("twine", "check", "--strict")
    checksums = (bundle_root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    expected = sorted(
        [
            f"{hashlib.sha256(sdist_bytes).hexdigest()}  python/{sdist_name}",
            f"{hashlib.sha256(linux_bytes).hexdigest()}  python/{linux_name}",
            f"{hashlib.sha256(win_bytes).hexdigest()}  python/{win_name}",
        ],
        key=lambda line: line.split("  ", maxsplit=1)[1],
    )
    assert checksums == expected


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_assemble_bundle_rejects_missing_duplicate_mismatched_and_nonempty_dest(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "bundle_err")
    sdist_dir = tmp_path / "dist" / "sdist"
    sdist_dir.mkdir(parents=True)
    _ = (sdist_dir / f"{module.PACKAGE_NAME}-1.2.3.tar.gz").write_bytes(b"sdist")
    empty_wheels = tmp_path / "dist" / "empty-wheels"
    empty_wheels.mkdir(parents=True)
    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", lambda *_cmd, **_kw: "1.2.3\n")

    with pytest.raises(module.ArtifactError, match="No .whl distributions found"):
        _ = module.assemble_bundle(sdist_dir, empty_wheels, tmp_path / "out1")

    dup_wheels = tmp_path / "dist" / "dup-wheels"
    (dup_wheels / "a").mkdir(parents=True)
    (dup_wheels / "b").mkdir(parents=True)
    wheel_name = f"{module.PACKAGE_NAME}-1.2.3-py3-none-any.whl"
    _ = (dup_wheels / "a" / wheel_name).write_bytes(b"w1")
    _ = (dup_wheels / "b" / wheel_name).write_bytes(b"w2")
    with pytest.raises(module.ArtifactError, match="Duplicate distribution filename"):
        _ = module.assemble_bundle(sdist_dir, dup_wheels, tmp_path / "out2")

    ok_wheels = tmp_path / "dist" / "ok-wheels"
    ok_wheels.mkdir(parents=True)
    _ = (ok_wheels / wheel_name).write_bytes(b"wheel")
    monkeypatch.setattr(module, "_run", lambda *_cmd, **_kw: "2.0.0\n")
    with pytest.raises(module.ArtifactError, match="expected"):
        _ = module.assemble_bundle(sdist_dir, ok_wheels, tmp_path / "out3")

    monkeypatch.setattr(module, "_run", lambda *_cmd, **_kw: "1.2.3\n")
    existing_bundle = tmp_path / "existing-bundle"
    existing_bundle.mkdir()
    _ = (existing_bundle / "SHA256SUMS").write_text("stale\n", encoding="utf-8")
    with pytest.raises(module.ArtifactError, match="already contains release bundle files"):
        _ = module.assemble_bundle(sdist_dir, ok_wheels, existing_bundle)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_main_returns_exit_2_on_artifact_error(
    robust_demo: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_artifacts_script(robust_demo, "main_err")

    assert module.main(["bundle", "--sdist-dir", str(tmp_path / "missing")]) == 2
    assert "does not exist" in capsys.readouterr().err
