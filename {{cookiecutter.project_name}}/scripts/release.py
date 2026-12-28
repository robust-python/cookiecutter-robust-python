"""Release version preparation, metadata validation, changelog notes, and Git tagging."""

import argparse
{%- if cookiecutter.add_rust_extension %}
import json
{%- endif %}
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
{%- if cookiecutter.add_rust_extension %}
from typing import cast
{%- endif %}


REPO_ROOT: Path = Path(__file__).resolve().parent.parent
CHANGELOG: Path = REPO_ROOT / "CHANGELOG.md"
{%- if cookiecutter.add_rust_extension %}
RUST_WORKSPACE_MANIFEST: Path = REPO_ROOT / "rust" / "Cargo.toml"
{%- if cookiecutter.publish_rust_package %}
RUST_CORE_MANIFEST: Path = REPO_ROOT / "rust" / "core" / "Cargo.toml"
{%- endif %}
{%- endif %}

SEMVER_PATTERN: re.Pattern[str] = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-rc\.(0|[1-9]\d*))?$")
INCREMENT_KEYWORDS: frozenset[str] = frozenset({"MAJOR", "MINOR", "PATCH"})
MAIN_BRANCH: str = "main"
DEVELOP_BRANCH: str = "develop"
RELEASE_BRANCH_PREFIX: str = "release/"
HOTFIX_BRANCH_PREFIX: str = "hotfix/"
{%- if cookiecutter.add_rust_extension %}
RELEASE_OWNED_FILES: tuple[str, ...] = (
    "pyproject.toml",
    "uv.lock",
    "CHANGELOG.md",
    "rust/Cargo.toml",
    "rust/Cargo.lock",
)
{%- else %}
RELEASE_OWNED_FILES: tuple[str, ...] = ("pyproject.toml", "uv.lock", "CHANGELOG.md")
{%- endif %}
_GIT_NOT_ANCESTOR_EXIT_CODE = 1


class ReleaseError(Exception):
    """Raised when a release precondition, command, or metadata check fails."""


def _tool(name: str) -> str:
    """Resolve a dev tool from the active virtual environment without escaping to ambient PATH."""
    if sys.executable:
        bin_dir = Path(sys.executable).parent.absolute()
        candidate = bin_dir / (f"{name}.exe" if os.name == "nt" else name)
        if candidate.is_file() and (os.name == "nt" or os.access(candidate, os.X_OK)):
            return str(candidate)
        if sys.prefix != sys.base_prefix:
            raise ReleaseError(f"Required dev tool {name!r} was not found in active virtual environment {bin_dir}.")
    return name


def _run(*command: str | Path, capture: bool = False) -> str:
    """Run one subprocess at REPO_ROOT without echoing potentially sensitive trailing arguments."""
    argv = tuple(str(part) for part in command)
    try:
        completed = subprocess.run(
            argv,
            check=True,
            cwd=REPO_ROOT,
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE if capture else None,
        )
    except OSError as error:
        raise ReleaseError(f"Could not run {argv[0]!r}: {error}.") from error
    except UnicodeError as error:
        raise ReleaseError(f"Command {argv[0]!r} produced invalid UTF-8 output.") from error
    except subprocess.CalledProcessError as error:
        raise ReleaseError(f"Command {argv[0]!r} failed with exit code {error.returncode}.") from error
    return completed.stdout if capture else ""


def _require_output(*command: str | Path) -> str:
    """Run one subprocess and require nonempty standard output."""
    output = _run(*command, capture=True).strip()
    if not output:
        raise ReleaseError(f"Command {str(command[0])!r} returned empty standard output.")
    return output


def _git_exit_code(*args: str, action: str) -> int:
    """Run one quiet Git probe at REPO_ROOT and return its exit code."""
    try:
        completed = subprocess.run(
            ("git", *args),
            cwd=REPO_ROOT,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise ReleaseError(f"Could not run 'git' to {action}: {error}.") from error
    return completed.returncode


def _git_ref_exists(ref: str) -> bool:
    """Return whether a fully qualified Git ref exists in REPO_ROOT, failing on Git errors."""
    code = _git_exit_code("show-ref", "--verify", "--quiet", ref, action=f"inspect Git ref {ref!r}")
    if code == 0:
        return True
    if code == 1:
        return False
    raise ReleaseError(f"Git could not inspect ref {ref!r} (exit code {code}).")


def _is_ancestor(ancestor: str, descendant: str) -> bool:
    """Return whether ancestor is contained in descendant, failing on Git errors."""
    code = _git_exit_code(
        "merge-base",
        "--is-ancestor",
        ancestor,
        descendant,
        action=f"verify whether {ancestor!r} is contained in {descendant!r}",
    )
    if code == 0:
        return True
    if code == _GIT_NOT_ANCESTOR_EXIT_CODE:
        return False
    raise ReleaseError(f"Git could not verify whether {ancestor!r} is contained in {descendant!r}.")


def _require_clean_worktree(action: str) -> None:
    """Require no tracked or untracked local edits before running a Git-mutating action."""
    if _run("git", "status", "--porcelain", "--untracked-files=normal", capture=True).strip():
        raise ReleaseError(f"Working tree is not clean. Commit or stash changes before {action}.")


def _current_branch() -> str | None:
    """Return the active local branch name, None if HEAD is detached, or fail on Git errors."""
    try:
        completed = subprocess.run(
            ("git", "symbolic-ref", "--quiet", "--short", "HEAD"),
            cwd=REPO_ROOT,
            check=False,
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise ReleaseError(f"Could not run 'git' to inspect the current branch: {error}.") from error
    except UnicodeError as error:
        raise ReleaseError("Git returned invalid UTF-8 for the current branch name.") from error
    if completed.returncode == 0:
        branch = completed.stdout.strip()
        if not branch:
            raise ReleaseError("Git returned an empty branch name for HEAD.")
        return branch
    if completed.returncode == 1:
        return None
    raise ReleaseError(f"Git could not inspect the current branch (exit code {completed.returncode}).")


def _require_branch_matches_origin(branch: str) -> None:
    """Require local branch and origin/<branch> to exist and point to the exact same commit."""
    local_ref = f"refs/heads/{branch}"
    remote_ref = f"refs/remotes/origin/{branch}"
    if not _git_ref_exists(local_ref):
        raise ReleaseError(f"Local branch {branch!r} does not exist.")
    if not _git_ref_exists(remote_ref):
        raise ReleaseError(f"Remote branch 'origin/{branch}' does not exist; push {branch!r} to 'origin' first.")
    local_sha = _require_output("git", "rev-parse", local_ref)
    remote_sha = _require_output("git", "rev-parse", remote_ref)
    if local_sha == remote_sha:
        return
    if _is_ancestor(local_ref, remote_ref):
        raise ReleaseError(f"Branch {branch!r} is behind 'origin/{branch}'. Pull the latest changes first.")
    if _is_ancestor(remote_ref, local_ref):
        raise ReleaseError(f"Branch {branch!r} is ahead of 'origin/{branch}'. Push or reconcile it first.")
    raise ReleaseError(f"Branch {branch!r} has diverged from 'origin/{branch}'. Reconcile it first.")


def _require_hotfix_not_behind_origin(branch: str) -> None:
    """When origin/<hotfix> exists, require local HEAD to contain it (ahead is allowed)."""
    remote_ref = f"refs/remotes/origin/{branch}"
    if not _git_ref_exists(remote_ref) or _is_ancestor(remote_ref, "HEAD"):
        return
    if _is_ancestor("HEAD", remote_ref):
        raise ReleaseError(f"Hotfix branch {branch!r} is behind 'origin/{branch}'. Pull the latest changes first.")
    raise ReleaseError(f"Hotfix branch {branch!r} has diverged from 'origin/{branch}'. Reconcile it first.")


def _cz_version() -> str:
    """Read the authoritative project version from Commitizen."""
    return _require_output(_tool("cz"), "version", "--project")


def _validate_semver(value: str, *, label: str) -> str:
    """Validate that a normalized version matches X.Y.Z or X.Y.Z-rc.N."""
    if SEMVER_PATTERN.fullmatch(value) is None:
        raise ReleaseError(f"{label} {value!r} must match SemVer2 (X.Y.Z or X.Y.Z-rc.N).")
    return value


def _verify_head_sha(expected_sha: str) -> None:
    """Require HEAD to match the exact expected commit SHA."""
    normalized = expected_sha.strip()
    if not normalized:
        raise ReleaseError("Expected commit SHA must not be empty.")
    actual_sha = _require_output("git", "rev-parse", "HEAD")
    if actual_sha != normalized:
        raise ReleaseError(f"Checked-out commit {actual_sha} does not match expected {normalized}.")


def extract_changelog_section(changelog: Path, version: str) -> str:
    """Extract the single Commitizen-generated section for a version from CHANGELOG.md."""
    if not changelog.is_file():
        raise ReleaseError("CHANGELOG.md does not exist; run release-prepare first.")
    heading_prefix = f"## v{version} ("
    try:
        lines = changelog.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        raise ReleaseError(f"Could not read changelog {changelog}.") from error
    matching = [index for index, line in enumerate(lines) if line.startswith(heading_prefix)]
    if len(matching) != 1:
        raise ReleaseError(f"CHANGELOG.md must contain exactly one {heading_prefix!r} heading.")
    start = matching[0]
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end]).strip()
{%- if cookiecutter.add_rust_extension %}


def validate_cargo_workspace_versions(metadata_text: str, expected_version: str) -> None:
    """Require every Cargo workspace package to match the Commitizen version."""
    try:
        payload = cast("object", json.loads(metadata_text))
    except json.JSONDecodeError as error:
        raise ReleaseError("Cargo returned invalid JSON workspace metadata.") from error
    if not isinstance(payload, dict):
        raise ReleaseError("Cargo workspace metadata must be a JSON object.")
    packages = cast("dict[object, object]", payload).get("packages")
    if not isinstance(packages, list):
        raise ReleaseError("Cargo workspace metadata does not contain a package list.")
    versions: set[str] = set()
    for package in cast("list[object]", packages):
        version = cast("dict[object, object]", package).get("version") if isinstance(package, dict) else None
        if not isinstance(version, str):
            raise ReleaseError("Cargo workspace metadata contains a package without a valid version.")
        versions.add(version)
    if versions != {expected_version}:
        raise ReleaseError(f"Cargo workspace versions {sorted(versions)!r} do not match Commitizen {expected_version}.")


def _verify_cargo_workspace(expected_version: str) -> None:
    """Check locked Cargo workspace metadata matches expected_version."""
    metadata_text = _require_output(
        "cargo",
        "metadata",
        "--locked",
        "--no-deps",
        "--format-version",
        "1",
        "--manifest-path",
        RUST_WORKSPACE_MANIFEST,
    )
    validate_cargo_workspace_versions(metadata_text, expected_version)
{%- endif %}


def _parse_prepare_request(requested: str | None, *, prerelease: str | None) -> tuple[str | None, list[str]]:
    """Validate prepare inputs and return an explicit SemVer2 version or Commitizen bump flags."""
    if prerelease is not None and prerelease != "rc":
        raise ReleaseError(f"Unsupported prerelease phase {prerelease!r}; only 'rc' is supported.")
    bump_args: list[str] = []
    if requested is not None:
        normalized = requested.strip()
        if not normalized:
            raise ReleaseError("Requested release version or increment must not be empty.")
        if normalized.upper() not in INCREMENT_KEYWORDS:
            if prerelease is not None:
                raise ReleaseError("Do not combine an explicit version with --prerelease.")
            return _validate_semver(normalized.removeprefix("v"), label="Version"), []
        bump_args.extend(("--increment", normalized.upper()))
    if prerelease is not None:
        bump_args.extend(("--prerelease", prerelease))
    return None, bump_args


def _require_supported_prepare_branch() -> str:
    """Return the current branch if it is valid for release-prepare, otherwise fail."""
    branch = _current_branch()
    if branch is None:
        raise ReleaseError("HEAD is detached. Switch to 'develop' or a 'hotfix/*' branch before preparing a release.")
    if branch == MAIN_BRANCH:
        raise ReleaseError(
            "Do not run release-prepare on 'main'. Create 'hotfix/<name>' from 'main', commit the fix, and re-run."
        )
    if branch == DEVELOP_BRANCH or (
        branch.startswith(HOTFIX_BRANCH_PREFIX) and len(branch) > len(HOTFIX_BRANCH_PREFIX)
    ):
        return branch
    raise ReleaseError(
        f"Branch {branch!r} is not supported for release-prepare. Run from 'develop' or a 'hotfix/*' branch."
    )


def _sync_and_verify_origin(branch: str) -> bool:
    """Fetch origin with tags/pruning when configured and verify required branches are in sync."""
    remotes = {line.strip() for line in _run("git", "remote", capture=True).splitlines() if line.strip()}
    if "origin" not in remotes:
        return False
    _ = _run("git", "fetch", "origin", "--tags", "--prune")
    _require_branch_matches_origin(MAIN_BRANCH)
    if branch == DEVELOP_BRANCH:
        _require_branch_matches_origin(DEVELOP_BRANCH)
    else:
        _require_hotfix_not_behind_origin(branch)
    return True


def _validate_hotfix_ancestry(branch: str) -> None:
    """Require a hotfix branch to sit ahead of main without pulling in unreleased develop commits."""
    main_ref = f"refs/heads/{MAIN_BRANCH}"
    if not _is_ancestor(main_ref, "HEAD"):
        raise ReleaseError(f"Hotfix branch {branch!r} is not based on 'main'.")
    if _require_output("git", "rev-list", "--count", f"{main_ref}..HEAD") == "0":
        raise ReleaseError(f"Hotfix branch {branch!r} has no commits ahead of 'main'. Commit the hotfix changes first.")
    develop_ref = f"refs/heads/{DEVELOP_BRANCH}"
    if _git_ref_exists(develop_ref) and not _is_ancestor(develop_ref, main_ref) and _is_ancestor(develop_ref, "HEAD"):
        raise ReleaseError(
            f"Hotfix branch {branch!r} includes unreleased commits from 'develop'. Branch hotfixes from 'main'."
        )


def _validate_prepare_context() -> tuple[str, bool]:
    """Validate clean tree, branch context, local main, origin freshness, and ancestry."""
    _require_clean_worktree("preparing a release")
    branch = _require_supported_prepare_branch()
    if not _git_ref_exists(f"refs/heads/{MAIN_BRANCH}"):
        raise ReleaseError("Local branch 'main' does not exist.")
    has_origin = _sync_and_verify_origin(branch)
    if branch == DEVELOP_BRANCH:
        if not _is_ancestor(f"refs/heads/{MAIN_BRANCH}", f"refs/heads/{DEVELOP_BRANCH}"):
            raise ReleaseError(
                "Branch 'main' is not contained in 'develop'. Backmerge 'main' into 'develop' before preparing a release."
            )
    else:
        _validate_hotfix_ancestry(branch)
    return branch, has_origin


def prepare_release(requested: str | None = None, *, prerelease: str | None = None) -> str:
    """Prepare a release or hotfix commit, creating release/<version> when run from develop."""
    explicit_version, bump_args = _parse_prepare_request(requested, prerelease=prerelease)
    branch, has_origin = _validate_prepare_context()
    if explicit_version is not None:
        current_version = _cz_version()
        if explicit_version == current_version:
            raise ReleaseError(f"Requested release version {explicit_version!r} matches current version.")
        version = explicit_version
    else:
        output = _require_output(_tool("cz"), "bump", "--get-next", "--yes", *bump_args)
        version = _validate_semver(output.splitlines()[-1].strip().removeprefix("v"), label="Commitizen next version")
    if _git_ref_exists(f"refs/tags/v{version}"):
        raise ReleaseError(f"Release tag 'v{version}' already exists.")
    if branch == DEVELOP_BRANCH:
        release_branch = f"{RELEASE_BRANCH_PREFIX}{version}"
        if _git_ref_exists(f"refs/heads/{release_branch}"):
            raise ReleaseError(f"Release branch {release_branch!r} already exists.")
        if has_origin and _git_ref_exists(f"refs/remotes/origin/{release_branch}"):
            raise ReleaseError(f"Remote release branch 'origin/{release_branch}' already exists.")
        _ = _run("git", "checkout", "-b", release_branch)
    _ = _run(
        _tool("cz"),
        "bump",
        version,
        "--version-files-only",
        "--changelog",
        "--check-consistency",
        "--yes",
    )
{%- if cookiecutter.add_rust_extension %}
    _ = _run("cargo", "update", "--workspace", "--manifest-path", RUST_WORKSPACE_MANIFEST)
    _verify_cargo_workspace(version)
{%- endif %}
    _ = extract_changelog_section(CHANGELOG, version)
    _ = _run("git", "add", "--", *RELEASE_OWNED_FILES)
    _ = _run("git", "commit", "-m", f"chore(release): v{version}")
    return version


def _verify_annotated_tag(tag: str, *, expected_version: str, main_ref: str, expected_sha: str | None) -> None:
    """Validate an annotated vX.Y.Z[-rc.N] tag against Commitizen, target commit, and main_ref."""
    if not tag.startswith("v"):
        raise ReleaseError(f"Release tag {tag!r} must start with 'v'.")
    _ = _validate_semver(tag.removeprefix("v"), label="Release tag")
    expected_tag = f"v{expected_version}"
    if tag != expected_tag:
        raise ReleaseError(f"Release tag {tag!r} does not match {expected_tag!r}.")
    if _require_output("git", "cat-file", "-t", f"refs/tags/{tag}") != "tag":
        raise ReleaseError(f"Release tag {tag!r} must be annotated.")
    target_sha = expected_sha.strip() if expected_sha is not None else _require_output("git", "rev-parse", "HEAD")
    tagged_commit = _require_output("git", "rev-parse", f"refs/tags/{tag}^0")
    if tagged_commit != target_sha:
        raise ReleaseError(f"Release tag {tag!r} targets {tagged_commit}, expected {target_sha}.")
    if not _is_ancestor(f"refs/tags/{tag}^0", main_ref):
        raise ReleaseError(f"Release tag {tag!r} is not contained in {main_ref!r}.")


def check_release(
    *,
    expected_sha: str | None = None,
    tag: str | None = None,
    main_ref: str = "origin/main",
) -> str:
    """Validate version, changelog, lockfiles, and optional commit SHA and annotated tag."""
    if expected_sha is not None:
        _verify_head_sha(expected_sha)
    version = _validate_semver(_cz_version(), label="Commitizen version")
    _ = extract_changelog_section(CHANGELOG, version)
    _ = _run("uv", "lock", "--check")
{%- if cookiecutter.add_rust_extension %}
    _verify_cargo_workspace(version)
{%- endif %}
    if tag is not None:
        normalized_main_ref = main_ref.strip()
        if not normalized_main_ref:
            raise ReleaseError("--main-ref must not be empty.")
        _verify_annotated_tag(tag, expected_version=version, main_ref=normalized_main_ref, expected_sha=expected_sha)
    return version


def write_release_notes(requested_version: str | None = None, output_path: Path | None = None) -> Path:
    """Write the single validated changelog section for the prepared or tagged version."""
    project_version = _cz_version()
    version = project_version if requested_version is None else requested_version.strip().removeprefix("v")
    if not version:
        raise ReleaseError("Requested release-notes version must not be empty.")
    if version != project_version:
        raise ReleaseError(f"Requested notes for {version}, but Commitizen reports {project_version}.")
    section = extract_changelog_section(CHANGELOG, version)
    destination = (output_path or REPO_ROOT / "release-notes.md").resolve()
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        _ = destination.write_text(section.rstrip() + "\n", encoding="utf-8")
    except OSError as error:
        raise ReleaseError(f"Could not write release notes to {destination}: {error}.") from error
    return destination


def create_release_tag(requested_version: str | None = None) -> str:
    """Create a local annotated Git tag for the prepared release version on a clean tree."""
    _require_clean_worktree("tagging a release")
    project_version = _cz_version()
    target_version = project_version if requested_version is None else requested_version.strip().removeprefix("v")
    _ = _validate_semver(target_version, label="Requested tag version")
    if target_version != project_version:
        raise ReleaseError(
            f"Requested tag 'v{target_version}' does not match Commitizen project version {project_version!r}."
        )
    tag = f"v{target_version}"
    if _git_ref_exists(f"refs/tags/{tag}"):
        raise ReleaseError(f"Release tag {tag!r} already exists.")
    _ = _run("git", "tag", "--annotate", tag, "--message", f"Release {tag}")
    return tag
{%- if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}


def publish_rust() -> None:
    """Publish the reusable Rust core crate from a validated stable annotated tag."""
    raw_tags = _run("git", "tag", "--points-at", "HEAD", capture=True)
    release_tags = [
        line.strip()
        for line in raw_tags.splitlines()
        if line.strip().startswith("v") and SEMVER_PATTERN.fullmatch(line.strip().removeprefix("v")) is not None
    ]
    if not release_tags:
        raise ReleaseError("HEAD must sit on an annotated release tag before publishing to crates.io.")
    if len(release_tags) > 1:
        raise ReleaseError(f"Multiple release tags point at HEAD: {sorted(release_tags)!r}.")
    tag = release_tags[0]
    if _require_output("git", "cat-file", "-t", f"refs/tags/{tag}") != "tag":
        raise ReleaseError(f"Release tag {tag!r} must be annotated.")
    if "-rc." in tag:
        raise ReleaseError(f"Refusing to publish release candidate tag {tag!r} to crates.io.")
    project_version = _cz_version()
    if tag != f"v{project_version}":
        raise ReleaseError(f"Tag {tag!r} does not match Commitizen project version {project_version!r}.")
    _verify_cargo_workspace(project_version)
    _ = _run("cargo", "publish", "--locked", "--manifest-path", RUST_CORE_MANIFEST)
{%- endif %}


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for release operations."""
    parser = argparse.ArgumentParser(prog="release.py")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare_cmd = subparsers.add_parser("prepare", help="Prepare a release/hotfix branch, bump metadata, and commit.")
    _ = prepare_cmd.add_argument("requested_version", nargs="?", default=None)
    _ = prepare_cmd.add_argument("--prerelease", default=None)

    check_cmd = subparsers.add_parser("check", help="Validate release metadata, locks, and optional tag.")
    _ = check_cmd.add_argument("--expected-sha", default=None)
    _ = check_cmd.add_argument("--tag", default=None)
    _ = check_cmd.add_argument("--main-ref", default="origin/main")

    notes_cmd = subparsers.add_parser("notes", help="Extract changelog notes for the release version.")
    _ = notes_cmd.add_argument("requested_version", nargs="?", default=None)
    _ = notes_cmd.add_argument("output_path", nargs="?", type=Path, default=None)

    tag_cmd = subparsers.add_parser("tag", help="Create a local annotated Git tag for the release.")
    _ = tag_cmd.add_argument("requested_version", nargs="?", default=None)
{%- if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}

    _ = subparsers.add_parser("publish-rust", help="Publish the Rust core crate from a stable tag.")
{%- endif %}
    return parser


def _opt_str(namespace: argparse.Namespace, name: str) -> str | None:
    """Read an optional string attribute from parsed argparse arguments."""
    value: object = getattr(namespace, name, None)
    return value if isinstance(value, str) else None


def _opt_path(namespace: argparse.Namespace, name: str) -> Path | None:
    """Read an optional Path attribute from parsed argparse arguments."""
    value: object = getattr(namespace, name, None)
    return value if isinstance(value, Path) else None


def main(argv: Sequence[str] | None = None) -> int:
    """Run one release command and return a process exit code."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    command = _opt_str(args, "command")
    try:
        if command == "prepare":
            print(prepare_release(_opt_str(args, "requested_version"), prerelease=_opt_str(args, "prerelease")))
        elif command == "check":
            raw_main_ref = _opt_str(args, "main_ref")
            _ = check_release(
                expected_sha=_opt_str(args, "expected_sha"),
                tag=_opt_str(args, "tag"),
                main_ref="origin/main" if raw_main_ref is None else raw_main_ref,
            )
        elif command == "notes":
            _ = write_release_notes(_opt_str(args, "requested_version"), _opt_path(args, "output_path"))
        elif command == "tag":
            print(create_release_tag(_opt_str(args, "requested_version")))
{%- if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}
        elif command == "publish-rust":
            publish_rust()
{%- endif %}
    except ReleaseError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
