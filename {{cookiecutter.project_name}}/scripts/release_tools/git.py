"""Git release-state validation."""

from .errors import CommandExecutionError
from .errors import GitReleaseError
from .metadata import commitizen_project_version
from .process import CommandRunner


_GIT_NOT_ANCESTOR_EXIT_CODE = 1


def validate_release_tag(runner: CommandRunner, tag: str, main_ref: str) -> None:
    """Require an annotated release tag matching Commitizen on the main branch."""
    expected_tag = f"v{commitizen_project_version(runner)}"
    if tag != expected_tag:
        raise GitReleaseError(f"Release tag {tag!r} does not match {expected_tag!r}.")
    try:
        tag_type = runner.require_output("git", "cat-file", "-t", f"refs/tags/{tag}")
    except CommandExecutionError as error:
        raise GitReleaseError(f"Git could not inspect release tag {tag!r}.") from error
    if tag_type != "tag":
        raise GitReleaseError(f"Release tag {tag!r} must be annotated.")
    try:
        runner.run("git", "merge-base", "--is-ancestor", f"refs/tags/{tag}^0", main_ref)
    except CommandExecutionError as error:
        if error.exit_code == _GIT_NOT_ANCESTOR_EXIT_CODE:
            raise GitReleaseError(f"Release tag {tag!r} is not contained in {main_ref!r}.") from error
        raise GitReleaseError(
            f"Git could not verify whether release tag {tag!r} is contained in {main_ref!r}."
        ) from error
