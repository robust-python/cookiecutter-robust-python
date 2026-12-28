import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests.constants import COOKIECUTTER_FOLDER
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
@pytest.mark.parametrize(
    ("robust_demo__add_rust_extension", "robust_demo__publish_rust_package"),
    [(False, False), (True, False)],
    indirect=True,
    ids=["pure-python", "maturin-private"],
)
def test_release_script_gates_publish_rust_via_constants(
    robust_demo: Path,
    robust_demo__add_rust_extension: bool,
) -> None:
    module = _load_release_script(robust_demo, f"gate_pub_{robust_demo__add_rust_extension}")

    assert module.ADD_RUST_EXTENSION is robust_demo__add_rust_extension
    assert module.PUBLISH_RUST_PACKAGE is False
    with pytest.raises(module.ReleaseError, match="Rust crate publication is disabled"):
        module.publish_rust()
    with pytest.raises(SystemExit) as exc_info:
        _ = module._build_parser().parse_args(["publish-rust"])
    assert exc_info.value.code == 2


def test_template_scripts_avoid_jinja_block_conditionals() -> None:
    scripts_dir = COOKIECUTTER_FOLDER / "scripts"
    block_hits = [
        script.name for script in sorted(scripts_dir.glob("*.py")) if "{%" in script.read_text(encoding="utf-8")
    ]
    assert block_hits == []


def _init_gitflow_repo(
    tmp_path: Path,
    suffix: str,
    *,
    with_origin: bool = False,
    with_rust: bool = False,
) -> tuple[Path, Path | None]:
    repo = tmp_path / suffix
    repo.mkdir()
    _ = init_git_repo(repo)
    _ = (repo / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "0.0.0"\n', encoding="utf-8")
    _ = (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    _ = (repo / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
    files = ["pyproject.toml", "uv.lock", "CHANGELOG.md"]
    if with_rust:
        (repo / "rust").mkdir()
        _ = (repo / "rust" / "Cargo.toml").write_text('[workspace.package]\nversion = "0.0.0"\n', encoding="utf-8")
        _ = (repo / "rust" / "Cargo.lock").write_text("version = 3\n", encoding="utf-8")
        files.extend(["rust/Cargo.toml", "rust/Cargo.lock"])
    _ = run_git(repo, "add", "--", *files)
    _ = run_git(repo, "commit", "-m", "chore: seed release metadata")
    _ = run_git(repo, "checkout", "-b", "develop", "main")
    _ = (repo / "feature.txt").write_text("feature\n", encoding="utf-8")
    _ = run_git(repo, "add", "feature.txt")
    _ = run_git(repo, "commit", "-m", "feat: add feature")

    origin: Path | None = None
    if with_origin:
        origin = tmp_path / f"{suffix}-origin.git"
        origin.mkdir()
        _ = run_git(origin, "init", "--bare", "--initial-branch", "main")
        _ = run_git(repo, "remote", "add", "origin", str(origin))
        _ = run_git(repo, "push", "-u", "origin", "main", "develop")
    return repo, origin


def _write_stubbed_release_files(repo: Path, bumped: str, *, with_rust: bool, write_stray_file: bool) -> None:
    _ = (repo / "pyproject.toml").write_text(f'[project]\nname = "demo"\nversion = "{bumped}"\n', encoding="utf-8")
    _ = (repo / "uv.lock").write_text(f'version = "{bumped}"\n', encoding="utf-8")
    _ = (repo / "CHANGELOG.md").write_text(f"# Changelog\n\n## v{bumped} (2026-01-01)\n\n- change\n", encoding="utf-8")
    if with_rust:
        _ = (repo / "rust" / "Cargo.toml").write_text(f'[workspace.package]\nversion = "{bumped}"\n', encoding="utf-8")
    if write_stray_file:
        _ = (repo / "unowned.tmp").write_text("do not stage\n", encoding="utf-8")


def _stub_bump_runner(
    module: ModuleType,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    next_version: str,
    current_version: str = "0.0.0",
    with_rust: bool = False,
    write_stray_file: bool = False,
    fail_commit: bool = False,
) -> list[tuple[object, ...]]:
    original_run = module._run
    recorded: list[tuple[object, ...]] = []

    def fake_run(*command: object, capture: bool = False) -> str:
        recorded.append(command)
        if command[:3] == ("cz", "version", "--project"):
            return f"{current_version}\n"
        if command[:1] == ("cz",):
            if "--get-next" in command:
                return f"v{next_version}\n"
            _write_stubbed_release_files(repo, str(command[2]), with_rust=with_rust, write_stray_file=write_stray_file)
            return ""
        if command[:1] == ("cargo",):
            if "update" in command:
                _ = (repo / "rust" / "Cargo.lock").write_text(f'version = "{next_version}"\n', encoding="utf-8")
                return ""
            if capture and "metadata" in command:
                return json.dumps({"packages": [{"version": next_version}]})
        if fail_commit and command[:2] == ("git", "commit"):
            raise module.ReleaseError("simulated commit hook failure")
        return str(original_run(*command, capture=capture))

    monkeypatch.setattr(module, "_run", fake_run)
    return recorded


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False, True], indirect=True)
def test_prepare_release_from_develop_creates_release_branch_and_commits_owned_files(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    robust_demo__add_rust_extension: bool,
) -> None:
    repo, origin = _init_gitflow_repo(
        tmp_path,
        f"prepare_inc_{robust_demo__add_rust_extension}",
        with_origin=True,
        with_rust=robust_demo__add_rust_extension,
    )
    assert origin is not None
    module = _load_release_script(robust_demo, f"prepare_inc_{robust_demo__add_rust_extension}")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "CHANGELOG", repo / "CHANGELOG.md")
    if robust_demo__add_rust_extension:
        monkeypatch.setattr(module, "RUST_WORKSPACE_MANIFEST", repo / "rust" / "Cargo.toml")
    monkeypatch.setattr(module, "_tool", _stub_tool)
    calls = _stub_bump_runner(
        module,
        repo,
        monkeypatch,
        next_version="1.4.0-rc.1",
        with_rust=robust_demo__add_rust_extension,
        write_stray_file=True,
    )

    resolved = module.prepare_release("minor", prerelease="rc")

    assert resolved == "1.4.0-rc.1"
    assert run_git(repo, "symbolic-ref", "--short", "HEAD") == "release/1.4.0-rc.1"
    assert run_git(repo, "log", "-1", "--format=%s") == "chore(release): v1.4.0-rc.1"
    committed_files = set(run_git(repo, "show", "--name-only", "--pretty=format:", "HEAD").splitlines())
    assert committed_files == set(module.RELEASE_OWNED_FILES)
    assert "unowned.tmp" not in committed_files
    assert "release/1.4.0-rc.1" not in run_git(origin, "branch", "--list")
    assert any(call[-4:] == ("--increment", "MINOR", "--prerelease", "rc") for call in calls)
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
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    requested: str | None,
    expected_version: str,
    calls_get_next: bool,
) -> None:
    repo, _ = _init_gitflow_repo(tmp_path, "prepare_modes")
    module = _load_release_script(robust_demo, "prepare_modes")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "CHANGELOG", repo / "CHANGELOG.md")
    monkeypatch.setattr(module, "_tool", _stub_tool)
    calls = _stub_bump_runner(module, repo, monkeypatch, next_version=expected_version)

    assert module.prepare_release(requested) == expected_version
    assert any("--get-next" in call for call in calls) is calls_get_next
    assert run_git(repo, "symbolic-ref", "--short", "HEAD") == f"release/{expected_version}"
    assert run_git(repo, "log", "-1", "--format=%s") == f"chore(release): v{expected_version}"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_prepare_release_from_hotfix_branch_commits_in_place(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, origin = _init_gitflow_repo(tmp_path, "prepare_hotfix", with_origin=True)
    assert origin is not None
    _ = run_git(repo, "checkout", "-b", "hotfix/fix-auth", "main")
    _ = (repo / "hotfix.txt").write_text("fix\n", encoding="utf-8")
    _ = run_git(repo, "add", "hotfix.txt")
    _ = run_git(repo, "commit", "-m", "fix: repair auth")

    module = _load_release_script(robust_demo, "prepare_hotfix")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "CHANGELOG", repo / "CHANGELOG.md")
    monkeypatch.setattr(module, "_tool", _stub_tool)
    _ = _stub_bump_runner(module, repo, monkeypatch, next_version="0.1.1")

    assert module.prepare_release("patch") == "0.1.1"
    assert run_git(repo, "symbolic-ref", "--short", "HEAD") == "hotfix/fix-auth"
    assert run_git(repo, "log", "-1", "--format=%s") == "chore(release): v0.1.1"
    assert "hotfix/fix-auth" not in run_git(origin, "branch", "--list")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("setup_mode", "expected_error"),
    [
        ("main", "Do not run release-prepare on 'main'"),
        ("feature", "not supported for release-prepare"),
        ("release", "not supported for release-prepare"),
        ("detached", "HEAD is detached"),
        ("dirty-untracked", "Working tree is not clean"),
        ("dirty-tracked", "Working tree is not clean"),
        ("dirty-staged", "Working tree is not clean"),
    ],
    ids=["main", "feature", "release", "detached", "dirty-untracked", "dirty-tracked", "dirty-staged"],
)
def test_prepare_release_rejects_disallowed_branch_or_dirty_tree(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    setup_mode: str,
    expected_error: str,
) -> None:
    repo, _ = _init_gitflow_repo(tmp_path, f"prepare_ctx_{setup_mode}")
    if setup_mode == "main":
        _ = run_git(repo, "checkout", "main")
    elif setup_mode == "feature":
        _ = run_git(repo, "checkout", "-b", "feature/work")
    elif setup_mode == "release":
        _ = run_git(repo, "checkout", "-b", "release/0.1.0")
    elif setup_mode == "detached":
        _ = run_git(repo, "checkout", "--detach", "HEAD")
    elif setup_mode == "dirty-untracked":
        _ = (repo / "untracked.txt").write_text("dirty\n", encoding="utf-8")
    elif setup_mode == "dirty-tracked":
        _ = (repo / "README.md").write_text("# Modified\n", encoding="utf-8")
    elif setup_mode == "dirty-staged":
        _ = (repo / "staged.txt").write_text("staged\n", encoding="utf-8")
        _ = run_git(repo, "add", "staged.txt")

    module = _load_release_script(robust_demo, f"prepare_ctx_{setup_mode}")
    monkeypatch.setattr(module, "REPO_ROOT", repo)

    with pytest.raises(module.ReleaseError, match=expected_error):
        _ = module.prepare_release("0.1.0")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        ("unbackmerged-main", "Backmerge 'main' into 'develop'"),
        ("missing-local-main", "Local branch 'main' does not exist"),
        ("hotfix-empty", "no commits ahead of 'main'"),
        ("hotfix-not-based-on-main", "not based on 'main'"),
        ("hotfix-branched-from-develop", "includes unreleased commits from 'develop'"),
    ],
    ids=[
        "unbackmerged-main",
        "missing-local-main",
        "hotfix-empty",
        "hotfix-not-based-on-main",
        "hotfix-branched-from-develop",
    ],
)
def test_prepare_release_enforces_main_ancestry_and_hotfix_commits(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
    expected_error: str,
) -> None:
    repo, _ = _init_gitflow_repo(tmp_path, f"prepare_anc_{scenario}")
    if scenario == "unbackmerged-main":
        _ = run_git(repo, "checkout", "main")
        _ = (repo / "hotfix.txt").write_text("hotfix\n", encoding="utf-8")
        _ = run_git(repo, "add", "hotfix.txt")
        _ = run_git(repo, "commit", "-m", "fix: hotfix on main")
        _ = run_git(repo, "checkout", "develop")
    elif scenario == "missing-local-main":
        _ = run_git(repo, "branch", "-D", "main")
    elif scenario == "hotfix-empty":
        _ = run_git(repo, "checkout", "-b", "hotfix/empty", "main")
    elif scenario == "hotfix-not-based-on-main":
        _ = run_git(repo, "checkout", "-b", "hotfix/stale", "main")
        _ = (repo / "hotfix.txt").write_text("fix\n", encoding="utf-8")
        _ = run_git(repo, "add", "hotfix.txt")
        _ = run_git(repo, "commit", "-m", "fix: stale")
        _ = run_git(repo, "checkout", "main")
        _ = (repo / "main-only.txt").write_text("newer\n", encoding="utf-8")
        _ = run_git(repo, "add", "main-only.txt")
        _ = run_git(repo, "commit", "-m", "chore: advance main")
        _ = run_git(repo, "checkout", "hotfix/stale")
    elif scenario == "hotfix-branched-from-develop":
        _ = run_git(repo, "checkout", "-b", "hotfix/from-develop", "develop")

    module = _load_release_script(robust_demo, f"prepare_anc_{scenario}")
    monkeypatch.setattr(module, "REPO_ROOT", repo)

    with pytest.raises(module.ReleaseError, match=expected_error):
        _ = module.prepare_release("0.1.1")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("drift", "expected_error"),
    [
        ("develop-behind", "behind 'origin/develop'"),
        ("develop-ahead", "ahead of 'origin/develop'"),
        ("develop-diverged", "diverged from 'origin/develop'"),
        ("missing-origin-develop", "Remote branch 'origin/develop' does not exist"),
        ("main-behind-on-hotfix", "behind 'origin/main'"),
        ("hotfix-behind-origin", "behind 'origin/hotfix/shared'"),
        ("hotfix-diverged-origin", "diverged from 'origin/hotfix/shared'"),
    ],
    ids=[
        "develop-behind",
        "develop-ahead",
        "develop-diverged",
        "missing-origin-develop",
        "main-behind-on-hotfix",
        "hotfix-behind-origin",
        "hotfix-diverged-origin",
    ],
)
def test_prepare_release_rejects_out_of_sync_origin_branches(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    drift: str,
    expected_error: str,
) -> None:
    repo, origin = _init_gitflow_repo(tmp_path, f"prepare_origin_{drift}", with_origin=True)
    assert origin is not None
    peer = tmp_path / f"peer_{drift}"
    _ = run_git(tmp_path, "clone", str(origin), str(peer))
    _ = run_git(peer, "config", "user.name", "Peer")
    _ = run_git(peer, "config", "user.email", "peer@example.invalid")
    _ = run_git(peer, "config", "commit.gpgsign", "false")

    if drift in {"develop-behind", "develop-diverged"}:
        _ = run_git(peer, "checkout", "develop")
        _ = (peer / "remote.txt").write_text("remote\n", encoding="utf-8")
        _ = run_git(peer, "add", "remote.txt")
        _ = run_git(peer, "commit", "-m", "feat: remote commit")
        _ = run_git(peer, "push", "origin", "develop")
    if drift in {"develop-ahead", "develop-diverged"}:
        _ = (repo / "local.txt").write_text("local\n", encoding="utf-8")
        _ = run_git(repo, "add", "local.txt")
        _ = run_git(repo, "commit", "-m", "feat: local unpushed commit")
    if drift == "missing-origin-develop":
        _ = run_git(origin, "branch", "-D", "develop")
    if drift == "main-behind-on-hotfix":
        _ = run_git(repo, "checkout", "-b", "hotfix/fix", "main")
        _ = (repo / "fix.txt").write_text("fix\n", encoding="utf-8")
        _ = run_git(repo, "add", "fix.txt")
        _ = run_git(repo, "commit", "-m", "fix: local")
        _ = run_git(peer, "checkout", "main")
        _ = (peer / "remote-main.txt").write_text("remote\n", encoding="utf-8")
        _ = run_git(peer, "add", "remote-main.txt")
        _ = run_git(peer, "commit", "-m", "chore: remote main advance")
        _ = run_git(peer, "push", "origin", "main")
    if drift in {"hotfix-behind-origin", "hotfix-diverged-origin"}:
        _ = run_git(repo, "checkout", "-b", "hotfix/shared", "main")
        _ = (repo / "fix.txt").write_text("fix\n", encoding="utf-8")
        _ = run_git(repo, "add", "fix.txt")
        _ = run_git(repo, "commit", "-m", "fix: initial")
        _ = run_git(repo, "push", "-u", "origin", "hotfix/shared")
        _ = run_git(peer, "fetch", "origin")
        _ = run_git(peer, "checkout", "hotfix/shared")
        _ = (peer / "peer-fix.txt").write_text("peer\n", encoding="utf-8")
        _ = run_git(peer, "add", "peer-fix.txt")
        _ = run_git(peer, "commit", "-m", "fix: peer addition")
        _ = run_git(peer, "push", "origin", "hotfix/shared")
        if drift == "hotfix-diverged-origin":
            _ = (repo / "local-fix.txt").write_text("local\n", encoding="utf-8")
            _ = run_git(repo, "add", "local-fix.txt")
            _ = run_git(repo, "commit", "-m", "fix: local addition")

    module = _load_release_script(robust_demo, f"prepare_origin_{drift}")
    monkeypatch.setattr(module, "REPO_ROOT", repo)

    with pytest.raises(module.ReleaseError, match=expected_error):
        _ = module.prepare_release("0.1.0")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_prepare_release_allows_hotfix_when_develop_is_ancestor_of_main(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _ = _init_gitflow_repo(tmp_path, "prepare_hotfix_post_release")
    _ = run_git(repo, "checkout", "main")
    _ = run_git(repo, "merge", "--no-ff", "develop", "-m", "Merge release into main")
    _ = run_git(repo, "checkout", "-b", "hotfix/post-release", "main")
    _ = (repo / "hotfix.txt").write_text("fix\n", encoding="utf-8")
    _ = run_git(repo, "add", "hotfix.txt")
    _ = run_git(repo, "commit", "-m", "fix: post-release hotfix")

    module = _load_release_script(robust_demo, "prepare_hotfix_post_release")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "CHANGELOG", repo / "CHANGELOG.md")
    monkeypatch.setattr(module, "_tool", _stub_tool)
    _ = _stub_bump_runner(module, repo, monkeypatch, next_version="0.1.1")

    assert module.prepare_release("patch") == "0.1.1"
    assert run_git(repo, "symbolic-ref", "--short", "HEAD") == "hotfix/post-release"
    assert run_git(repo, "log", "-1", "--format=%s") == "chore(release): v0.1.1"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_prepare_release_allows_hotfix_ahead_of_origin_and_prunes_deleted_origin_hotfix(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, origin = _init_gitflow_repo(tmp_path, "prepare_hotfix_ahead", with_origin=True)
    assert origin is not None
    _ = run_git(repo, "checkout", "-b", "hotfix/ahead", "main")
    _ = (repo / "fix1.txt").write_text("fix1\n", encoding="utf-8")
    _ = run_git(repo, "add", "fix1.txt")
    _ = run_git(repo, "commit", "-m", "fix: first")
    _ = run_git(repo, "push", "-u", "origin", "hotfix/ahead")
    _ = (repo / "fix2.txt").write_text("fix2\n", encoding="utf-8")
    _ = run_git(repo, "add", "fix2.txt")
    _ = run_git(repo, "commit", "-m", "fix: second local commit")

    module = _load_release_script(robust_demo, "prepare_hotfix_ahead")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "CHANGELOG", repo / "CHANGELOG.md")
    monkeypatch.setattr(module, "_tool", _stub_tool)
    _ = _stub_bump_runner(module, repo, monkeypatch, next_version="0.1.1")

    assert module.prepare_release("patch") == "0.1.1"
    assert run_git(repo, "log", "-1", "--format=%s") == "chore(release): v0.1.1"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("conflict", "requested", "expected_error"),
    [
        ("local-branch", "1.2.0", "Release branch 'release/1.2.0' already exists"),
        ("remote-branch", "1.2.0", "Remote release branch 'origin/release/1.2.0' already exists"),
        ("local-tag", "1.2.1", "Release tag 'v1.2.1' already exists"),
        ("remote-tag", "1.2.2", "Release tag 'v1.2.2' already exists"),
        ("same-version", "0.0.0", "matches current version"),
    ],
    ids=["local-branch", "remote-branch", "local-tag", "remote-tag", "same-version"],
)
def test_prepare_release_rejects_existing_refs_or_unchanged_version_without_branching(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    conflict: str,
    requested: str,
    expected_error: str,
) -> None:
    repo, origin = _init_gitflow_repo(tmp_path, f"prepare_conflict_{conflict}", with_origin=True)
    assert origin is not None
    if conflict == "local-branch":
        _ = run_git(repo, "branch", "release/1.2.0")
    elif conflict == "remote-branch":
        _ = run_git(origin, "branch", "release/1.2.0", "develop")
    elif conflict == "local-tag":
        _ = run_git(repo, "tag", "--annotate", "v1.2.1", "--message", "Release v1.2.1")
    elif conflict == "remote-tag":
        peer = tmp_path / "peer_tag"
        _ = run_git(tmp_path, "clone", str(origin), str(peer))
        _ = run_git(peer, "config", "user.name", "Peer")
        _ = run_git(peer, "config", "user.email", "peer@example.invalid")
        _ = run_git(peer, "config", "tag.gpgsign", "false")
        _ = run_git(peer, "tag", "--annotate", "v1.2.2", "--message", "Remote release")
        _ = run_git(peer, "push", "origin", "v1.2.2")

    module = _load_release_script(robust_demo, f"prepare_conflict_{conflict}")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "CHANGELOG", repo / "CHANGELOG.md")
    monkeypatch.setattr(module, "_tool", _stub_tool)
    _ = _stub_bump_runner(module, repo, monkeypatch, next_version=requested, current_version="0.0.0")

    with pytest.raises(module.ReleaseError, match=expected_error):
        _ = module.prepare_release(requested)
    assert run_git(repo, "symbolic-ref", "--short", "HEAD") == "develop"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_prepare_release_preserves_branch_and_partial_edits_when_commit_fails(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _ = _init_gitflow_repo(tmp_path, "prepare_preserve")
    module = _load_release_script(robust_demo, "prepare_preserve")
    monkeypatch.setattr(module, "REPO_ROOT", repo)
    monkeypatch.setattr(module, "CHANGELOG", repo / "CHANGELOG.md")
    monkeypatch.setattr(module, "_tool", _stub_tool)
    _ = _stub_bump_runner(module, repo, monkeypatch, next_version="1.3.0", fail_commit=True)

    with pytest.raises(module.ReleaseError, match="simulated commit hook failure"):
        _ = module.prepare_release("1.3.0")

    assert run_git(repo, "symbolic-ref", "--short", "HEAD") == "release/1.3.0"
    assert 'version = "1.3.0"' in (repo / "pyproject.toml").read_text(encoding="utf-8")
    assert "## v1.3.0 (" in (repo / "CHANGELOG.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
@pytest.mark.parametrize(
    ("requested", "prerelease", "expected_error"),
    [
        ("", None, "must not be empty"),
        ("   ", None, "must not be empty"),
        ("1.2.0", "rc", "Do not combine an explicit version with --prerelease"),
        ("minor", "alpha", "only 'rc' is supported"),
        ("not-a-version", None, "must match SemVer2"),
    ],
    ids=["empty", "whitespace", "explicit-with-prerelease", "unsupported-prerelease", "invalid-semver"],
)
def test__parse_prepare_request_rejects_invalid_version_inputs(
    robust_demo: Path,
    requested: str,
    prerelease: str | None,
    expected_error: str,
) -> None:
    module = _load_release_script(robust_demo, "prepare_invalid")

    with pytest.raises(module.ReleaseError, match=expected_error):
        _ = module._parse_prepare_request(requested, prerelease=prerelease)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [False], indirect=True)
def test_git_probe_helpers_surface_fatal_exit_codes_instead_of_collapsing(
    robust_demo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    non_repo = tmp_path / "not-a-git-repo"
    non_repo.mkdir()
    module = _load_release_script(robust_demo, "git_fatal")
    monkeypatch.setattr(module, "REPO_ROOT", non_repo)

    with pytest.raises(module.ReleaseError, match="Git could not inspect ref"):
        _ = module._git_ref_exists("refs/heads/main")
    with pytest.raises(module.ReleaseError, match="Git could not verify whether"):
        _ = module._is_ancestor("HEAD", "HEAD")
    with pytest.raises(module.ReleaseError, match="Git could not inspect the current branch"):
        _ = module._current_branch()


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
