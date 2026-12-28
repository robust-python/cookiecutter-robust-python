import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests.util import init_git_repo
from tests.util import run_git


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
def test_smoke_test_artifact_uses_isolated_python_and_reinstall_package(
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

    assert len(recorded) == 3
    assert recorded[0][0][:2] == ("uv", "venv")
    assert "--reinstall-package" in recorded[1][0]
    assert module.PROJECT_NAME in recorded[1][0]
    assert recorded[2][0][1:3] == ("-I", "-c")
    assert ("._native" in str(recorded[2][0][3])) is robust_demo__add_rust_extension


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
        assert "sdist" in calls[0]
        assert str(calls[0][0]).endswith(("maturin", "maturin.exe"))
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
        del cwd
        calls.append(command)
        if capture and command[:3] == ("uv", "python", "find"):
            return "/fake/python\n"
        _ = (out_dir / f"{module.PACKAGE_NAME}-1.2.3-py3-none-any.whl").write_bytes(b"wheel")
        return ""

    monkeypatch.setattr(module, "_run", fake_run)
    monkeypatch.setattr(module, "smoke_test_artifact", lambda _artifact, py: smoked.append(py))

    _ = module.build_wheel(out_dir)

    assert calls[1] == ("uv", "build", "--wheel", "--out-dir", out_dir.resolve(), "--python", "/fake/python")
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
def test_build_python_rejects_shared_output_dir_before_building(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "build_shared")
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(module, "_run", lambda *cmd, **_kw: calls.append(cmd) or "")

    shared = tmp_path / "shared"
    with pytest.raises(module.ArtifactError, match="distinct"):
        _ = module.build_python(shared, shared)

    assert calls == []


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("setup_kind", "expected_error"),
    [
        ("stray-file", "already contains entries"),
        ("existing-file-as-dir", "not a directory"),
    ],
    ids=["stray-file-in-wheel-dir", "wheel-out-dir-is-file"],
)
def test_build_python_rejects_nonempty_or_file_wheel_dir_before_building_sdist(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    setup_kind: str,
    expected_error: str,
) -> None:
    module = _load_artifacts_script(robust_demo, f"build_pre_{setup_kind}")
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(module, "_run", lambda *cmd, **_kw: calls.append(cmd) or "")
    sdist_dir = tmp_path / "sdist"
    wheel_dir = tmp_path / "wheels"
    if setup_kind == "stray-file":
        wheel_dir.mkdir()
        _ = (wheel_dir / "README.txt").write_text("stray\n", encoding="utf-8")
    else:
        _ = wheel_dir.write_text("not-a-dir\n", encoding="utf-8")

    with pytest.raises(module.ArtifactError, match=expected_error):
        _ = module.build_python(sdist_dir, wheel_dir)

    assert calls == []
    assert not sdist_dir.exists()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_assemble_bundle_copies_artifacts_runs_twine_and_writes_sha256sums(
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
    _ = (sdist_dir / ".gitignore").write_text("*\n", encoding="utf-8")

    wheels_dir = tmp_path / "dist" / "wheels"
    case_dir = wheels_dir / "python-any-py314"
    case_dir.mkdir(parents=True)
    wheel_bytes = b"wheel-payload"
    wheel_name = f"{module.PACKAGE_NAME}-1.2.3rc1-py3-none-any.whl"
    _ = (case_dir / wheel_name).write_bytes(wheel_bytes)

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

    bundle_root = module.assemble_bundle(sdist_dir, wheels_dir, out_dir, ["python-any-py314"])

    assert len(twine_calls) == 1
    assert "check" in twine_calls[0]
    assert "--strict" in twine_calls[0]
    checksums = (bundle_root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    expected_sdist_hash = hashlib.sha256(sdist_bytes).hexdigest()
    expected_wheel_hash = hashlib.sha256(wheel_bytes).hexdigest()
    assert checksums == sorted(
        [
            f"{expected_sdist_hash}  python/{sdist_name}",
            f"{expected_wheel_hash}  python/{wheel_name}",
        ],
        key=lambda line: line.split("  ", maxsplit=1)[1],
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_assemble_bundle_rejects_missing_expected_case_directory_with_artifact_error(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "bundle_missing_case")
    sdist_dir = tmp_path / "dist" / "sdist"
    sdist_dir.mkdir(parents=True)
    _ = (sdist_dir / f"{module.PACKAGE_NAME}-1.2.3.tar.gz").write_bytes(b"sdist")
    wheels_dir = tmp_path / "dist" / "wheels"
    wheels_dir.mkdir(parents=True)
    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", lambda *_cmd, **_kw: "1.2.3\n")

    with pytest.raises(module.ArtifactError, match="does not exist"):
        _ = module.assemble_bundle(sdist_dir, wheels_dir, tmp_path / "out", ["missing-case"])


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    "bad_cases",
    [[], ["a/b"], [".."], ["a", "a"], ["C:"]],
    ids=["empty", "slash", "dotdot", "duplicate", "windows-drive"],
)
def test_assemble_bundle_rejects_invalid_expected_case_names(
    robust_demo: Path,
    tmp_path: Path,
    bad_cases: list[str],
) -> None:
    module = _load_artifacts_script(robust_demo, "bundle_bad_cases")

    with pytest.raises(module.ArtifactError):
        _ = module.assemble_bundle(tmp_path / "s", tmp_path / "w", tmp_path / "o", bad_cases)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_assemble_bundle_rejects_unexpected_case_directory(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "bundle_unexpected")
    sdist_dir = tmp_path / "dist" / "sdist"
    sdist_dir.mkdir(parents=True)
    _ = (sdist_dir / f"{module.PACKAGE_NAME}-1.2.3.tar.gz").write_bytes(b"sdist")
    wheels_dir = tmp_path / "dist" / "wheels"
    (wheels_dir / "expected-case").mkdir(parents=True)
    _ = (wheels_dir / "expected-case" / f"{module.PACKAGE_NAME}-1.2.3-py3-none-any.whl").write_bytes(b"wheel")
    (wheels_dir / "extra-case").mkdir()
    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", lambda *_cmd, **_kw: "1.2.3\n")

    with pytest.raises(module.ArtifactError, match="Unexpected entries"):
        _ = module.assemble_bundle(sdist_dir, wheels_dir, tmp_path / "out", ["expected-case"])


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_assemble_bundle_rejects_version_mismatch_and_nonempty_destination(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_artifacts_script(robust_demo, "bundle_ver_dest")
    sdist_dir = tmp_path / "dist" / "sdist"
    sdist_dir.mkdir(parents=True)
    _ = (sdist_dir / f"{module.PACKAGE_NAME}-1.2.3.tar.gz").write_bytes(b"sdist")
    wheels_dir = tmp_path / "dist" / "wheels"
    (wheels_dir / "case").mkdir(parents=True)
    _ = (wheels_dir / "case" / f"{module.PACKAGE_NAME}-1.2.3-py3-none-any.whl").write_bytes(b"wheel")
    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", lambda *_cmd, **_kw: "2.0.0\n")

    with pytest.raises(module.ArtifactError, match="expected"):
        _ = module.assemble_bundle(sdist_dir, wheels_dir, tmp_path / "out", ["case"])

    monkeypatch.setattr(module, "_run", lambda *_cmd, **_kw: "1.2.3\n")
    existing_bundle = tmp_path / "existing-bundle"
    existing_bundle.mkdir()
    _ = (existing_bundle / "SHA256SUMS").write_text("stale\n", encoding="utf-8")
    with pytest.raises(module.ArtifactError, match="already contains release bundle files"):
        _ = module.assemble_bundle(sdist_dir, wheels_dir, existing_bundle, ["case"])


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    "artifact_name",
    [
        "example-1.2.3rc1-py3-none-any.whl",
        "example-1.2.3-rc.1-py3-none-any.whl",
        "example-1.2.3-rc.1.tar.gz",
    ],
    ids=["pep440-rc-wheel", "semver-rc-wheel", "semver-rc-sdist"],
)
def test_publish_python_blocks_prerelease_and_malformed_rc_artifacts_on_pypi(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    artifact_name: str,
) -> None:
    repo = tmp_path / "pub-repo"
    repo.mkdir()
    _ = init_git_repo(repo)
    artifact = repo / artifact_name
    _ = artifact.write_bytes(b"dist")

    module = _load_artifacts_script(robust_demo, "pub_rc_file")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(module, "_run", lambda *cmd, **_kw: calls.append(cmd) or "")

    with pytest.raises(module.ArtifactError):
        module.publish_python([artifact], index="pypi")
    assert calls == []


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_publish_python_blocks_prerelease_git_tag_unless_allowed(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = tmp_path / "pub-tag-repo"
    repo.mkdir()
    _ = init_git_repo(repo)
    _ = run_git(repo, "tag", "--annotate", "v1.2.3-rc.1", "--message", "RC")
    wheel = repo / "example-1.2.3-py3-none-any.whl"
    _ = wheel.write_bytes(b"wheel")

    module = _load_artifacts_script(robust_demo, "pub_rc_tag")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "_tool", _stub_tool)
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(module, "_run", lambda *cmd, **_kw: calls.append(cmd) or "")

    with pytest.raises(module.ArtifactError, match="prerelease tag"):
        module.publish_python([wheel], index="pypi")
    assert calls == []

    module.publish_python([wheel], index="pypi", allow_prerelease=True)
    assert calls[-1][:2] == ("uv", "publish")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_publish_python_supports_testpypi_and_rejects_testpypi_with_publish_url(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    artifact = tmp_path / "example-1.2.3rc1-py3-none-any.whl"
    _ = artifact.write_bytes(b"wheel")
    module = _load_artifacts_script(robust_demo, "pub_testpypi")
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(module, "_tool", _stub_tool)
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(module, "_run", lambda *cmd, **_kw: calls.append(cmd) or "")

    module.publish_python([artifact], index="testpypi", trusted_publishing="never")
    assert calls[-1] == (
        "uv",
        "publish",
        "--trusted-publishing",
        "never",
        "--publish-url",
        "https://test.pypi.org/legacy/",
        artifact.resolve(),
    )

    with pytest.raises(module.ArtifactError, match="Do not combine"):
        module.publish_python([artifact], index="testpypi", publish_url="https://upload.pypi.org/legacy/")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_publish_python_tolerates_missing_git_executable_and_main_returns_exit_2_on_error(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    wheel = tmp_path / "example-1.2.3-py3-none-any.whl"
    _ = wheel.write_bytes(b"wheel")
    module = _load_artifacts_script(robust_demo, "pub_no_git")
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(module, "_tool", _stub_tool)
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(module, "_run", lambda *cmd, **_kw: calls.append(cmd) or "")

    def raise_missing_git(*_args: object, **_kwargs: object) -> object:
        raise FileNotFoundError("git not found")

    monkeypatch.setattr(module.subprocess, "run", raise_missing_git)

    assert module.main(["publish-python", str(wheel)]) == 0
    assert calls[-1][:2] == ("uv", "publish")
    assert module.main(["publish-python", str(tmp_path / "missing.whl")]) == 2
    assert "Invalid Python release artifacts" in capsys.readouterr().err
