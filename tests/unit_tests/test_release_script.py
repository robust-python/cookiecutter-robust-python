import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests.util import init_git_repo
from tests.util import run_git


def _load_release_script(project_dir: Path, suffix: str) -> ModuleType:
    script = project_dir / "scripts" / "release.py"
    spec = importlib.util.spec_from_file_location(f"_rendered_release_{suffix}", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stub_tool(name: str) -> str:
    return name


def _prepare_git_release_repo(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    version: str = "1.2.0",
    suffix: str = "repo",
) -> tuple[ModuleType, Path, str]:
    repo = tmp_path / suffix
    repo.mkdir()
    _ = init_git_repo(repo)
    changelog = repo / "CHANGELOG.md"
    _ = changelog.write_text(f"# Changelog\n\n## v{version} (2026-01-01)\n\n- change\n", encoding="utf-8")
    _ = run_git(repo, "add", "CHANGELOG.md")
    _ = run_git(repo, "commit", "-m", f"chore: release {version}")
    release_sha = run_git(repo, "rev-parse", "HEAD")

    module = _load_release_script(robust_demo, suffix)
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "CHANGELOG", changelog)
    monkeypatch.setattr(module, "_cz_version", lambda: version)
    original_run = module._run

    def run_skipping_uv_lock(*command: object, capture: bool = False) -> str:
        if command[:3] == ("uv", "lock", "--check"):
            return ""
        return str(original_run(*command, capture=capture))

    monkeypatch.setattr(module, "_run", run_skipping_uv_lock)
    return module, repo, release_sha


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test__tool_resolves_venv_binary_and_refuses_escape_from_active_venv(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_release_script(robust_demo, "tool_venv")
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    fake_py = venv_bin / "python"
    _ = fake_py.write_text("", encoding="utf-8")
    fake_cz = venv_bin / ("cz.exe" if sys.platform == "win32" else "cz")
    _ = fake_cz.write_text("", encoding="utf-8")
    fake_cz.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(fake_py))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path / "base"))

    assert module._tool("cz") == str(fake_cz.absolute())
    with pytest.raises(module.ReleaseError, match="not found in active virtual environment"):
        _ = module._tool("missing-dev-tool")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_extract_changelog_section_slices_requested_release_only(
    robust_demo: Path,
    tmp_path: Path,
) -> None:
    module = _load_release_script(robust_demo, "changelog")
    changelog = tmp_path / "CHANGELOG.md"
    _ = changelog.write_text(
        "# Changelog\n\n"
        "## v1.2.0 (2026-02-01)\n\n### Feat\n\n- second\n\n"
        "## v1.1.0 (2026-01-01)\n\n### Feat\n\n- first\n",
        encoding="utf-8",
    )

    section = module.extract_changelog_section(changelog, "1.2.0")

    assert "## v1.2.0 (2026-02-01)" in section
    assert "- second" in section
    assert "v1.1.0" not in section


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("content", "expected_error"),
    [
        (None, "CHANGELOG.md does not exist"),
        ("# Changelog\n\n## v1.0.0 (2026-01-01)\n", "must contain exactly one"),
        ("# Changelog\n\n## v1.2.0 (2026-01-01)\n\n## v1.2.0 (2026-01-02)\n", "must contain exactly one"),
    ],
    ids=["missing-file", "missing-version", "duplicate-version"],
)
def test_extract_changelog_section_rejects_invalid_changelog(
    robust_demo: Path,
    tmp_path: Path,
    content: str | None,
    expected_error: str,
) -> None:
    module = _load_release_script(robust_demo, "changelog_err")
    changelog = tmp_path / "CHANGELOG.md"
    if content is not None:
        _ = changelog.write_text(content, encoding="utf-8")

    with pytest.raises(module.ReleaseError, match=expected_error):
        _ = module.extract_changelog_section(changelog, "1.2.0")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_validate_cargo_workspace_versions_accepts_matching_versions(robust_demo: Path) -> None:
    module = _load_release_script(robust_demo, "cargo_meta_ok")
    valid = json.dumps({"packages": [{"version": "1.2.0"}, {"version": "1.2.0"}]})

    module.validate_cargo_workspace_versions(valid, "1.2.0")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize(
    ("payload", "expected_error"),
    [
        (json.dumps({"packages": [{"version": "1.2.0"}, {"version": "0.9.0"}]}), "do not match Commitizen"),
        ("{bad-json", "invalid JSON"),
        (json.dumps([]), "JSON object"),
        (json.dumps({"packages": "not-a-list"}), "package list"),
    ],
    ids=["mismatch", "bad-json", "non-object", "non-list-packages"],
)
def test_validate_cargo_workspace_versions_rejects_invalid_metadata(
    robust_demo: Path,
    payload: str,
    expected_error: str,
) -> None:
    module = _load_release_script(robust_demo, "cargo_meta_err")

    with pytest.raises(module.ReleaseError, match=expected_error):
        module.validate_cargo_workspace_versions(payload, "1.2.0")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_pure_python_release_script_omits_rust_helpers(robust_demo: Path) -> None:
    module = _load_release_script(robust_demo, "pure_no_rust")

    assert not hasattr(module, "validate_cargo_workspace_versions")
    assert not hasattr(module, "publish_rust")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_prepare_release_with_increment_and_prerelease(
    robust_demo: Path,
    monkeypatch: pytest.MonkeyPatch,
    robust_demo__add_rust_extension: bool,
) -> None:
    module = _load_release_script(robust_demo, f"prepare_inc_{robust_demo__add_rust_extension}")
    calls: list[tuple[object, ...]] = []

    def fake_run(*command: object, capture: bool = False) -> str:
        calls.append(command)
        if capture and "metadata" in command:
            return json.dumps({"packages": [{"version": "1.4.0-rc.1"}]})
        if capture and "--get-next" in command:
            return "1.4.0-rc.1\n"
        return ""

    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", fake_run)

    resolved = module.prepare_release("minor", prerelease="rc")

    assert resolved == "1.4.0-rc.1"
    assert calls[0][-4:] == ("--increment", "MINOR", "--prerelease", "rc")
    assert "1.4.0-rc.1" in calls[1]
    assert any(call[:3] == ("cargo", "update", "--workspace") for call in calls) is robust_demo__add_rust_extension


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("requested", "expected_version", "calls_get_next"),
    [
        ("v2.3.4", "2.3.4", False),
        ("2.3.4-rc.1", "2.3.4-rc.1", False),
        (None, "0.2.0", True),
    ],
    ids=["explicit-v-prefix", "explicit-rc", "auto-next"],
)
def test_prepare_release_handles_explicit_and_automatic_versions(
    robust_demo: Path,
    monkeypatch: pytest.MonkeyPatch,
    requested: str | None,
    expected_version: str,
    calls_get_next: bool,
) -> None:
    module = _load_release_script(robust_demo, "prepare_modes")
    calls: list[tuple[object, ...]] = []

    def fake_run(*command: object, capture: bool = False) -> str:
        calls.append(command)
        if capture and "--get-next" in command:
            return f"v{expected_version}\n"
        return ""

    monkeypatch.setattr(module, "_tool", _stub_tool)
    monkeypatch.setattr(module, "_run", fake_run)

    assert module.prepare_release(requested) == expected_version
    assert any("--get-next" in call for call in calls) is calls_get_next


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("requested", "prerelease"),
    [
        ("", None),
        ("1.2.0", "rc"),
        ("minor", "alpha"),
        ("not-a-version", None),
    ],
    ids=["empty", "explicit-with-prerelease", "unsupported-prerelease", "invalid-semver"],
)
def test_prepare_release_rejects_invalid_version_inputs(
    robust_demo: Path,
    requested: str,
    prerelease: str | None,
) -> None:
    module = _load_release_script(robust_demo, "prepare_invalid")

    with pytest.raises(module.ReleaseError):
        _ = module.prepare_release(requested, prerelease=prerelease)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_write_release_notes_writes_default_and_custom_paths_and_rejects_mismatch(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, repo, _ = _prepare_git_release_repo(robust_demo, tmp_path, monkeypatch, version="1.2.0", suffix="notes")
    custom_out = tmp_path / "nested" / "notes.md"

    default_path = module.write_release_notes()
    custom_path = module.write_release_notes("v1.2.0", custom_out)

    assert default_path == (repo / "release-notes.md").resolve()
    assert "## v1.2.0 (2026-01-01)" in default_path.read_text(encoding="utf-8")
    assert custom_path == custom_out.resolve()
    assert "## v1.2.0 (2026-01-01)" in custom_out.read_text(encoding="utf-8")
    with pytest.raises(module.ReleaseError, match="Commitizen reports 1.2.0"):
        _ = module.write_release_notes("9.9.9")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_create_release_tag_creates_annotated_tag_and_rejects_duplicates(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, repo, _ = _prepare_git_release_repo(robust_demo, tmp_path, monkeypatch, suffix="tag_ok")

    assert module.create_release_tag() == "v1.2.0"
    assert run_git(repo, "cat-file", "-t", "refs/tags/v1.2.0") == "tag"
    with pytest.raises(module.ReleaseError, match="already exists"):
        _ = module.create_release_tag()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_create_release_tag_rejects_dirty_tree_and_version_mismatch(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, repo, _ = _prepare_git_release_repo(robust_demo, tmp_path, monkeypatch, suffix="tag_err")

    with pytest.raises(module.ReleaseError, match="does not match Commitizen"):
        _ = module.create_release_tag("9.9.9")

    _ = (repo / "untracked.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(module.ReleaseError, match="Working tree is not clean"):
        _ = module.create_release_tag()


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_check_release_accepts_annotated_tag_on_main_and_rejects_sha_mismatch(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, repo, release_sha = _prepare_git_release_repo(robust_demo, tmp_path, monkeypatch, suffix="check_ok")
    _ = run_git(repo, "tag", "--annotate", "v1.2.0", "--message", "Release v1.2.0")

    assert module.check_release(expected_sha=release_sha, tag="v1.2.0", main_ref="main") == "1.2.0"
    with pytest.raises(module.ReleaseError, match="does not match expected"):
        _ = module.check_release(expected_sha="0" * 40, tag="v1.2.0", main_ref="main")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_check_release_rejects_lightweight_tag(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, repo, _ = _prepare_git_release_repo(robust_demo, tmp_path, monkeypatch, suffix="check_lightweight")
    _ = run_git(repo, "tag", "v1.2.0")

    with pytest.raises(module.ReleaseError, match="must be annotated"):
        _ = module.check_release(tag="v1.2.0", main_ref="main")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_check_release_rejects_tag_not_in_main_ancestry(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, repo, _ = _prepare_git_release_repo(robust_demo, tmp_path, monkeypatch, version="0.2.0", suffix="ancestry")
    _ = run_git(repo, "checkout", "-b", "feature", "HEAD~1")
    _ = (repo / "CHANGELOG.md").write_text("# Changelog\n\n## v0.2.0 (2026-01-01)\n\n- unmerged\n", encoding="utf-8")
    _ = run_git(repo, "add", "CHANGELOG.md")
    _ = run_git(repo, "commit", "-m", "feat: unmerged")
    _ = run_git(repo, "tag", "--annotate", "v0.2.0", "--message", "Release v0.2.0")

    with pytest.raises(module.ReleaseError, match="not contained in 'main'"):
        _ = module.check_release(tag="v0.2.0", main_ref="main")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_main_check_rejects_empty_main_ref_argument(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, repo, _ = _prepare_git_release_repo(robust_demo, tmp_path, monkeypatch, suffix="empty_main_ref")
    _ = run_git(repo, "tag", "--annotate", "v1.2.0", "--message", "Release v1.2.0")

    exit_code = module.main(["check", "--tag", "v1.2.0", "--main-ref", ""])

    assert exit_code == 2
    assert "--main-ref must not be empty" in capsys.readouterr().err


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_publish_rust_publishes_on_stable_annotated_tag(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = tmp_path / "rust-pub-ok"
    repo.mkdir()
    _ = init_git_repo(repo)
    _ = run_git(repo, "tag", "--annotate", "v1.2.3", "--message", "Release v1.2.3")

    module = _load_release_script(robust_demo, "publish_rust_ok")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "_cz_version", lambda: "1.2.3")
    cargo_calls: list[tuple[object, ...]] = []
    original_run = module._run

    def intercept_cargo(*command: object, capture: bool = False) -> str:
        if command and command[0] == "cargo":
            if capture and "metadata" in command:
                return json.dumps({"packages": [{"version": "1.2.3"}]})
            cargo_calls.append(command)
            return ""
        return str(original_run(*command, capture=capture))

    monkeypatch.setattr(module, "_run", intercept_cargo)

    module.publish_rust()

    assert cargo_calls == [("cargo", "publish", "--locked", "--manifest-path", module.RUST_CORE_MANIFEST)]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize(
    ("tags_to_create", "expected_error"),
    [
        ([], "annotated release tag"),
        ([("v1.2.3", False)], "must be annotated"),
        ([("v1.2.3-rc.1", True)], "release candidate"),
        ([("v1.2.3", True), ("v1.2.4", True)], "Multiple release tags"),
        ([("v9.9.9", True)], "does not match Commitizen"),
    ],
    ids=["untagged", "lightweight", "rc-tag", "multiple-tags", "version-mismatch"],
)
def test_publish_rust_rejects_invalid_tag_states(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tags_to_create: list[tuple[str, bool]],
    expected_error: str,
) -> None:
    repo = tmp_path / "rust-pub-err"
    repo.mkdir()
    _ = init_git_repo(repo)
    for tag_name, annotated in tags_to_create:
        if annotated:
            _ = run_git(repo, "tag", "--annotate", tag_name, "--message", tag_name)
        else:
            _ = run_git(repo, "tag", tag_name)

    module = _load_release_script(robust_demo, "publish_rust_err")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "_cz_version", lambda: "1.2.3")

    with pytest.raises(module.ReleaseError, match=expected_error):
        module.publish_rust()
