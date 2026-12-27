"""Typer CLI for provider-neutral release operations."""

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer

from .build import build_python_distributions
from .build import build_sdist
from .build import build_wheel
from .bundle import assemble_bundle
from .config import CONFIGURATION
from .config import ReleaseConfiguration
from .errors import InvalidArgumentsError
from .errors import ReleaseToolError
from .git import check_release_tag
from .git import create_release_tag
from .metadata import check_release
from .metadata import commitizen_project_version
from .metadata import prepare_python_release
from .metadata import resolve_next_version
from .metadata import write_release_notes
from .model import ArtifactCheckRequest
from .model import BundleRequest
from .model import PublishIndex
from .model import ReleaseTarget
from .model import SdistBuildRequest
from .model import TrustedPublishing
from .model import WheelBuildRequest
from .process import CommandRunner
from .publication import publish_python
{%- if cookiecutter.add_rust_extension %}
{%- if cookiecutter.publish_rust_package %}
from .rust import check_rust_semver
{%- endif %}
from .rust import package_rust
from .rust import prepare_rust_release
{%- if cookiecutter.publish_rust_package %}
from .rust import publish_rust
from .rust import publish_validated_rust
from .rust import validate_rust_publish_preconditions
{%- endif %}
{%- endif %}
from .smoke import check_artifact


app = typer.Typer(
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)

_EXPECTED_FAILURE_EXIT_CODE = 2
_UNEXPECTED_EXIT_CODE = 1


def _runner() -> CommandRunner:
    """Create the repository-scoped command boundary."""
    return CommandRunner.for_current_environment(CONFIGURATION.repository_root)


def _nonempty(value: str, parameter: str) -> str:
    """Reject an explicitly empty string argument."""
    if not value:
        raise InvalidArgumentsError(f"Parameter {parameter} must not be empty.")
    return value


def _nonempty_optional(value: str | None, parameter: str) -> str | None:
    """Reject an explicitly empty optional string argument."""
    return None if value is None else _nonempty(value, parameter)


@app.command("resolve-next-version")
def resolve_next_version_command(
    requested_version: Annotated[str | None, typer.Argument()] = None,
    prerelease: Annotated[str | None, typer.Option("--prerelease")] = None,
) -> None:
    """Print the resolved next release version without mutating files."""
    version = resolve_next_version(
        _runner(),
        _nonempty_optional(requested_version, "requested_version"),
        prerelease=_nonempty_optional(prerelease, "--prerelease"),
    )
    print(version)


def prepare_release(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    requested_version: str | None = None,
    *,
    prerelease: str | None = None,
) -> str:
    """Resolve one release version and update all configured project metadata and lockfiles."""
    version = resolve_next_version(runner, requested_version, prerelease=prerelease)
    prepare_python_release(runner, version)
{%- if cookiecutter.add_rust_extension %}
    prepare_rust_release(runner, configuration, version)
{%- else %}
    del configuration
{%- endif %}
    return version


def publish_release(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
    artifacts: tuple[Path, ...],
    *,
    index: PublishIndex = PublishIndex.PYPI,
    repository_url: str | None = None,
    trusted_publishing: TrustedPublishing = TrustedPublishing.AUTOMATIC,
    allow_prerelease: bool = False,
) -> None:
    """Validate all configured registry preconditions, then publish production artifacts."""
    if index is PublishIndex.TESTPYPI or repository_url is not None:
        raise InvalidArgumentsError(
            "Use `nox -s publish-python -- --index testpypi ...` for TestPyPI rehearsals; `release-publish` is for live releases."
        )
    if configuration.publishes_rust_package and allow_prerelease:
        raise InvalidArgumentsError(
            "`release-publish` rejects `--allow-prerelease` for public Rust crates; use `nox -s publish-python -- --allow-prerelease ...`."
        )
{%- if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}
    rust_release = validate_rust_publish_preconditions(runner, configuration)
{%- endif %}
    publish_python(
        runner,
        artifacts,
        index=index,
        repository_url=None,
        trusted_publishing=trusted_publishing,
        allow_prerelease=allow_prerelease,
    )
{%- if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}
    publish_validated_rust(runner, rust_release)
{%- endif %}


@app.command("prepare")
def prepare_command(
    requested_version: Annotated[str | None, typer.Argument()] = None,
    prerelease: Annotated[str | None, typer.Option("--prerelease")] = None,
) -> None:
    """Resolve one release version and update all configured project metadata and lockfiles."""
    version = prepare_release(
        _runner(),
        CONFIGURATION,
        _nonempty_optional(requested_version, "requested_version"),
        prerelease=_nonempty_optional(prerelease, "--prerelease"),
    )
    print(version)


@app.command("prepare-python")
def prepare_python_command(version: Annotated[str, typer.Argument()]) -> None:
    """Update Python metadata, uv.lock, and CHANGELOG.md for one version."""
    prepare_python_release(_runner(), _nonempty(version, "version"))


@app.command("check")
def check_command(
    expected_sha: Annotated[str | None, typer.Option("--expected-sha")] = None,
) -> None:
    """Validate Commitizen version, changelog, lockfiles, and optional checkout SHA."""
    _ = check_release(
        _runner(),
        CONFIGURATION,
        expected_sha=_nonempty_optional(expected_sha, "--expected-sha"),
    )


@app.command("check-tag")
def check_tag_command(
    tag: Annotated[str, typer.Argument()],
    main_ref: Annotated[str, typer.Option("--main-ref")] = "origin/main",
    expected_sha: Annotated[str | None, typer.Option("--expected-sha")] = None,
) -> None:
    """Validate an annotated stable or RC tag against Commitizen and origin/main."""
    runner = _runner()
    project_version = commitizen_project_version(runner)
    _ = check_release_tag(
        runner,
        _nonempty(tag, "tag"),
        expected_version=project_version,
        main_ref=_nonempty(main_ref, "--main-ref"),
        expected_sha=_nonempty_optional(expected_sha, "--expected-sha"),
    )


@app.command("tag")
def tag_command(
    version: Annotated[str | None, typer.Argument()] = None,
) -> None:
    """Create a local annotated release tag for the prepared version."""
    runner = _runner()
    expected_version = commitizen_project_version(runner)
    created = create_release_tag(
        runner,
        expected_version=expected_version,
        requested_version=_nonempty_optional(version, "version"),
    )
    print(created)


@app.command("notes")
def notes_command(
    requested_version: Annotated[str | None, typer.Argument()] = None,
    output_path: Annotated[Path | None, typer.Argument()] = None,
) -> None:
    """Write validated changelog release notes for the prepared or tagged version."""
    _ = write_release_notes(
        _runner(),
        CONFIGURATION,
        _nonempty_optional(requested_version, "requested_version"),
        output_path or CONFIGURATION.repository_root / "release-notes.md",
    )


@app.command("build-sdist")
def build_sdist_command(
    out_dir: Annotated[Path | None, typer.Option("--out-dir")] = None,
    smoke_python: Annotated[str | None, typer.Option("--smoke-python")] = None,
) -> None:
    """Build and consumer-test one Python source distribution."""
    _ = build_sdist(
        _runner(),
        CONFIGURATION,
        SdistBuildRequest(
            output_directory=out_dir or CONFIGURATION.repository_root / "dist" / "sdist",
            smoke_python=_nonempty_optional(smoke_python, "--smoke-python"),
        ),
    )


@app.command("build-wheel")
def build_wheel_command(
    out_dir: Annotated[Path | None, typer.Option("--out-dir")] = None,
    target: Annotated[str | None, typer.Option("--target")] = None,
    python_request: Annotated[str | None, typer.Option("--python")] = None,
    smoke_python: Annotated[list[str] | None, typer.Option("--smoke-python")] = None,
) -> None:
    """Build and consumer-test one Python wheel."""
    _ = build_wheel(
        _runner(),
        CONFIGURATION,
        WheelBuildRequest(
            output_directory=out_dir or CONFIGURATION.repository_root / "dist" / "wheels",
            target=ReleaseTarget.parse_optional(_nonempty_optional(target, "--target")),
            python_request=_nonempty_optional(python_request, "--python"),
            smoke_pythons=tuple(smoke_python or ()),
        ),
    )


@app.command("build-python")
def build_python_command(
    sdist_out_dir: Annotated[Path | None, typer.Option("--sdist-out-dir")] = None,
    wheel_out_dir: Annotated[Path | None, typer.Option("--wheel-out-dir")] = None,
    target: Annotated[str | None, typer.Option("--target")] = None,
    python_request: Annotated[str | None, typer.Option("--python")] = None,
    smoke_python: Annotated[list[str] | None, typer.Option("--smoke-python")] = None,
) -> None:
    """Build and consumer-test the Python sdist and local wheel."""
    parsed_target = ReleaseTarget.parse_optional(_nonempty_optional(target, "--target"))
    if CONFIGURATION.has_rust_extension and parsed_target is None:
        parsed_target = ReleaseTarget.for_current_host()
    sdist_request = SdistBuildRequest(
        output_directory=sdist_out_dir or CONFIGURATION.repository_root / "dist" / "sdist",
    )
    wheel_request = WheelBuildRequest(
        output_directory=wheel_out_dir or CONFIGURATION.repository_root / "dist" / "wheels",
        target=parsed_target,
        python_request=_nonempty_optional(python_request, "--python"),
        smoke_pythons=tuple(smoke_python or ()),
    )
    _ = build_python_distributions(
        _runner(),
        CONFIGURATION,
        sdist_request=sdist_request,
        wheel_request=wheel_request,
    )


@app.command("check-artifact")
def check_artifact_command(
    artifact: Annotated[Path, typer.Argument()],
    python_request: Annotated[str, typer.Option("--python")] = CONFIGURATION.max_python,
) -> None:
    """Install one wheel or source distribution into an isolated venv and import it."""
    check_artifact(
        _runner(),
        CONFIGURATION,
        ArtifactCheckRequest(artifact, _nonempty(python_request, "--python")),
    )


@app.command("bundle")
def bundle_command(
    sdist_dir: Annotated[Path, typer.Option("--sdist-dir")],
    wheels_dir: Annotated[Path, typer.Option("--wheels-dir")],
    out_dir: Annotated[Path, typer.Option("--out-dir")],
    expected_case: Annotated[list[str], typer.Option("--expected-case")],
    expected_sha: Annotated[str | None, typer.Option("--expected-sha")] = None,
) -> None:
    """Assemble and hash one verified Python release bundle."""
    _ = assemble_bundle(
        _runner(),
        CONFIGURATION,
        BundleRequest(
            sdist_directory=sdist_dir,
            wheels_directory=wheels_dir,
            output_directory=out_dir,
            expected_cases=tuple(expected_case),
            expected_sha=_nonempty_optional(expected_sha, "--expected-sha"),
        ),
    )


@app.command("publish-python")
def publish_python_command(
    artifacts: Annotated[list[Path], typer.Argument()],
    index: Annotated[PublishIndex, typer.Option("--index")] = PublishIndex.PYPI,
    publish_url: Annotated[str | None, typer.Option("--publish-url")] = None,
    trusted_publishing: Annotated[
        TrustedPublishing, typer.Option("--trusted-publishing")
    ] = TrustedPublishing.AUTOMATIC,
    allow_prerelease: Annotated[bool, typer.Option("--allow-prerelease")] = False,
) -> None:
    """Validate and upload explicit Python distributions via uv publish."""
    publish_python(
        _runner(),
        tuple(artifacts),
        index=index,
        repository_url=_nonempty_optional(publish_url, "--publish-url"),
        trusted_publishing=trusted_publishing,
        allow_prerelease=allow_prerelease,
    )


@app.command("release-publish")
def release_publish_command(
    artifacts: Annotated[list[Path], typer.Argument()],
    index: Annotated[PublishIndex, typer.Option("--index")] = PublishIndex.PYPI,
    publish_url: Annotated[str | None, typer.Option("--publish-url")] = None,
    trusted_publishing: Annotated[
        TrustedPublishing, typer.Option("--trusted-publishing")
    ] = TrustedPublishing.AUTOMATIC,
    allow_prerelease: Annotated[bool, typer.Option("--allow-prerelease")] = False,
) -> None:
    """Publish verified production artifacts to all configured registries."""
    publish_release(
        _runner(),
        CONFIGURATION,
        tuple(artifacts),
        index=index,
        repository_url=_nonempty_optional(publish_url, "--publish-url"),
        trusted_publishing=trusted_publishing,
        allow_prerelease=allow_prerelease,
    )
{%- if cookiecutter.add_rust_extension %}


@app.command("prepare-rust")
def prepare_rust_command(version: Annotated[str, typer.Argument()]) -> None:
    """Synchronize rust/Cargo.toml workspace version and refresh rust/Cargo.lock."""
    prepare_rust_release(_runner(), CONFIGURATION, _nonempty(version, "version"))


@app.command("package-rust")
def package_rust_command() -> None:
    """Package and verify the reusable Rust core crate."""
    package_rust(_runner(), CONFIGURATION)
{%- if cookiecutter.publish_rust_package %}


@app.command("check-rust-semver")
def check_rust_semver_command() -> None:
    """Compare the reusable Rust core API with its latest stable crates.io release."""
    check_rust_semver(_runner(), CONFIGURATION)


@app.command("publish-rust")
def publish_rust_command() -> None:
    """Publish the reusable Rust core crate from a validated stable tag."""
    publish_rust(_runner(), CONFIGURATION)
{%- endif %}
{%- endif %}


def main(argv: Sequence[str] | None = None) -> int:
    """Execute the release CLI and translate expected failures to exit code 2."""
    try:
        app(args=None if argv is None else list(argv), standalone_mode=True)
    except ReleaseToolError as error:
        print(f"Release tool error: {error}", file=sys.stderr)
        return _EXPECTED_FAILURE_EXIT_CODE
    except typer.Exit as exit_signal:
        return exit_signal.exit_code
    except SystemExit as exit_signal:
        if exit_signal.code is None:
            return 0
        if isinstance(exit_signal.code, int):
            return exit_signal.code
        print(f"Release tool error: {exit_signal.code}", file=sys.stderr)
        return _UNEXPECTED_EXIT_CODE
    except Exception as error:  # noqa: BLE001
        print(f"Unexpected release tool failure: {error}", file=sys.stderr)
        return _UNEXPECTED_EXIT_CODE
    return 0
