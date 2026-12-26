"""Git release-state verification and annotated tag creation."""

from .errors import CommandExecutionError
from .errors import GitReleaseError
from .model import ParsedReleaseTag
from .process import CommandRunner


_GIT_NOT_ANCESTOR_EXIT_CODE = 1


def verify_head_sha(runner: CommandRunner, expected_sha: str) -> None:
    """Require HEAD to point to the exact expected release commit."""
    normalized = expected_sha.strip()
    if not normalized:
        raise GitReleaseError("Expected commit SHA must not be empty.")
    try:
        actual_sha = runner.require_output("git", "rev-parse", "HEAD")
    except CommandExecutionError as error:
        raise GitReleaseError("Git could not resolve HEAD.") from error
    if actual_sha != normalized:
        raise GitReleaseError(f"Checked-out commit {actual_sha} does not match expected {normalized}.")


def tag_exists(runner: CommandRunner, tag: str) -> bool:
    """Return whether a Git tag reference currently exists locally."""
    try:
        runner.run("git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}")
    except CommandExecutionError:
        return False
    return True


def _verify_tag_commit(runner: CommandRunner, tag: str, expected_sha: str) -> None:
    """Require an existing tag to dereference to the exact expected commit."""
    normalized = expected_sha.strip()
    try:
        tagged_commit = runner.require_output("git", "rev-parse", f"refs/tags/{tag}^0")
    except CommandExecutionError as error:
        raise GitReleaseError(f"Git could not resolve commit for tag {tag!r}.") from error
    if tagged_commit != normalized:
        raise GitReleaseError(f"Release tag {tag!r} targets {tagged_commit}, expected {normalized}.")


def _verify_tag_ancestry(runner: CommandRunner, tag: str, main_ref: str) -> None:
    """Require the tagged commit to be reachable from the target main reference."""
    try:
        runner.run("git", "merge-base", "--is-ancestor", f"refs/tags/{tag}^0", main_ref)
    except CommandExecutionError as error:
        if error.exit_code == _GIT_NOT_ANCESTOR_EXIT_CODE:
            raise GitReleaseError(f"Release tag {tag!r} is not contained in {main_ref!r}.") from error
        raise GitReleaseError(
            f"Git could not verify whether release tag {tag!r} is contained in {main_ref!r}."
        ) from error


def check_release_tag(
    runner: CommandRunner,
    tag: str,
    *,
    expected_version: str,
    main_ref: str = "origin/main",
    expected_sha: str | None = None,
) -> ParsedReleaseTag:
    """Require an annotated release tag matching Commitizen on the main branch."""
    parsed = ParsedReleaseTag.parse(tag)
    expected_tag = f"v{expected_version}"
    if parsed.raw != expected_tag:
        raise GitReleaseError(f"Release tag {parsed.raw!r} does not match {expected_tag!r}.")
    try:
        tag_type = runner.require_output("git", "cat-file", "-t", f"refs/tags/{parsed.raw}")
    except CommandExecutionError as error:
        raise GitReleaseError(f"Git could not inspect release tag {parsed.raw!r}.") from error
    if tag_type != "tag":
        raise GitReleaseError(f"Release tag {parsed.raw!r} must be annotated.")
    if expected_sha is not None:
        _verify_tag_commit(runner, parsed.raw, expected_sha)
    else:
        try:
            head_sha = runner.require_output("git", "rev-parse", "HEAD")
        except CommandExecutionError as error:
            raise GitReleaseError("Git could not resolve HEAD.") from error
        _verify_tag_commit(runner, parsed.raw, head_sha)
    _verify_tag_ancestry(runner, parsed.raw, main_ref)
    return parsed


def head_release_tag(runner: CommandRunner) -> ParsedReleaseTag | None:
    """Return the unique annotated release tag pointing directly at HEAD, if one exists."""
    try:
        output = runner.run("git", "tag", "--points-at", "HEAD", capture_output=True)
    except CommandExecutionError:
        return None
    if not output:
        return None
    release_tags: list[ParsedReleaseTag] = []
    for raw_tag in (line.strip() for line in output.splitlines() if line.strip()):
        try:
            release_tags.append(ParsedReleaseTag.parse(raw_tag))
        except GitReleaseError:
            continue
    if not release_tags:
        return None
    if len(release_tags) > 1:
        names = sorted(tag.raw for tag in release_tags)
        raise GitReleaseError(f"Multiple release tags point at HEAD: {names!r}.")
    parsed = release_tags[0]
    try:
        tag_type = runner.require_output("git", "cat-file", "-t", f"refs/tags/{parsed.raw}")
    except CommandExecutionError as error:
        raise GitReleaseError(f"Git could not inspect release tag {parsed.raw!r}.") from error
    if tag_type != "tag":
        raise GitReleaseError(f"Release tag {parsed.raw!r} must be annotated.")
    return parsed


def create_release_tag(runner: CommandRunner, *, expected_version: str, requested_version: str | None = None) -> str:
    """Create a local annotated tag for the prepared release version on a clean tree."""
    status = runner.run("git", "status", "--porcelain", capture_output=True)
    if status and status.strip():
        raise GitReleaseError("Working tree is not clean. Commit or stash changes before tagging a release.")
    target_version = (requested_version or expected_version).removeprefix("v")
    parsed = ParsedReleaseTag.parse(f"v{target_version}")
    if parsed.version != expected_version:
        raise GitReleaseError(
            f"Requested tag {parsed.raw!r} does not match Commitizen project version {expected_version!r}."
        )
    if tag_exists(runner, parsed.raw):
        raise GitReleaseError(f"Release tag {parsed.raw!r} already exists.")
    runner.run("git", "tag", "--annotate", parsed.raw, "--message", f"Release {parsed.raw}")
    return parsed.raw
