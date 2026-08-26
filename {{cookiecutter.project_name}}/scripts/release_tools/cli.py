"""Typer interface for provider-neutral release operations."""

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer

from .build import build_validate_and_smoke_release
from .config import CONFIGURATION
from .errors import InvalidArgumentsError
from .errors import ReleaseToolError
from .git import validate_release_tag
from .metadata import prepare_release
from .metadata import validate_release
from .metadata import write_release_notes
from .model import BuildKind
from .model import BuildRequest
from .model import ReleaseTarget
from .model import SmokeTestRequest
from .model import TrustedPublishing
from .process import CommandRunner
from .publication import publish_python
from .publication import publish_rust
from .rust import check_rust_semver
from .smoke import smoke_test_artifact
from .smoke import validate_sdist


app = typer.Typer(
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)

_EXPECTED_FAILURE_EXIT_CODE = 2
_UNEXPECTED_EXIT_CODE = 1


def _runner() -> CommandRunner:
    """Create the repository-scoped command boundary."""
    return CommandRunner(CONFIGURATION.repository_root)


def _nonempty_optional(value: str | None, option: str) -> str | None:
    """Reject an explicitly empty optional string."""
    return None if value is None else _nonempty(value, option)


def _nonempty(value: str, parameter: str) -> str:
    """Reject an explicitly empty string."""
    if not value:
        raise InvalidArgumentsError(f"Parameter {parameter} must not be empty.")
    return value


@app.command("prepare-release")
def prepare_release_command(requested_version: Annotated[str, typer.Argument()]) -> None:
    """Have Commitizen prepare release metadata without committing or tagging."""
    prepare_release(_runner(), CONFIGURATION, _nonempty(requested_version, "requested_version"))


@app.command("validate-release")
def validate_release_command() -> None:
    """Validate Commitizen metadata and locked dependency state."""
    validate_release(_runner(), CONFIGURATION)


@app.command("validate-release-tag")
def validate_release_tag_command(
    tag: Annotated[str, typer.Argument()],
    main_ref: Annotated[str, typer.Argument()] = "origin/main",
) -> None:
    """Require an annotated release tag contained in the main branch."""
    validate_release_tag(_runner(), _nonempty(tag, "tag"), _nonempty(main_ref, "main_ref"))


@app.command("build-release")
def build_release_command(
    kind: Annotated[BuildKind, typer.Option("--kind")] = BuildKind.ALL,
    out_dir: Annotated[Path | None, typer.Option("--out-dir")] = None,
    target: Annotated[str | None, typer.Option("--target")] = None,
    python_request: Annotated[str | None, typer.Option("--python")] = None,
) -> None:
    """Build, validate, and consumer-test one release cell."""
    build_validate_and_smoke_release(
        _runner(),
        CONFIGURATION,
        BuildRequest(
            kind=kind,
            output_directory=out_dir or CONFIGURATION.repository_root / "dist",
            target=ReleaseTarget.parse_optional(_nonempty_optional(target, "--target")),
            python_request=_nonempty_optional(python_request, "--python"),
        ),
    )


@app.command("smoke-test-release")
def smoke_test_release_command(
    artifact: Annotated[Path, typer.Argument()],
    python_request: Annotated[str, typer.Option("--python")] = CONFIGURATION.default_python,
) -> None:
    """Install one distribution with its dependencies and import the package."""
    smoke_test_artifact(
        _runner(),
        CONFIGURATION,
        SmokeTestRequest(artifact, _nonempty(python_request, "--python")),
    )


@app.command("validate-release-sdist")
def validate_release_sdist_command(
    artifact: Annotated[Path, typer.Argument()],
    python_request: Annotated[str, typer.Option("--python")] = CONFIGURATION.default_python,
) -> None:
    """Validate and consumer-test an existing source distribution."""
    validate_sdist(
        _runner(),
        CONFIGURATION,
        SmokeTestRequest(artifact, _nonempty(python_request, "--python")),
    )


@app.command("release-notes")
def release_notes_command(
    version: Annotated[str, typer.Argument()],
    output_path: Annotated[Path, typer.Argument()],
) -> None:
    """Write Commitizen release notes to a forge-ready Markdown file."""
    write_release_notes(_runner(), _nonempty(version, "version"), output_path)


@app.command("publish-python")
def publish_python_command(
    artifacts: Annotated[list[Path], typer.Argument()],
    repository_url: Annotated[str | None, typer.Option("--repository-url")] = None,
    trusted_publishing: Annotated[TrustedPublishing, typer.Option("--trusted-publishing")] = (
        TrustedPublishing.AUTOMATIC
    ),
) -> None:
    """Publish explicitly selected Python artifacts."""
    publish_python(
        _runner(),
        tuple(artifacts),
        repository_url=_nonempty_optional(repository_url, "--repository-url"),
        trusted_publishing=trusted_publishing,
    )


def publish_rust_command() -> None:
    """Publish exactly the configured reusable Rust core."""
    publish_rust(_runner(), CONFIGURATION)


def check_rust_semver_command() -> None:
    """Compare the public Rust API with its latest stable release."""
    check_rust_semver(_runner(), CONFIGURATION)


if CONFIGURATION.publishes_rust_package:
    app.command("publish-rust")(publish_rust_command)
    app.command("check-rust-semver")(check_rust_semver_command)


def main(arguments: Sequence[str] | None = None) -> int:
    """Run one release command with a single expected-failure choke point."""
    try:
        app(
            args=None if arguments is None else list(arguments),
            prog_name="python -m scripts.release_tools",
            standalone_mode=True,
        )
    except ReleaseToolError as error:
        print(f"release-tools: error: {error}", file=sys.stderr)
        return _EXPECTED_FAILURE_EXIT_CODE
    except SystemExit as error:
        return error.code if isinstance(error.code, int) else _UNEXPECTED_EXIT_CODE
    return 0
