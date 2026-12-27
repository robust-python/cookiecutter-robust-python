"""Rust workspace release preparation, packaging, SemVer checks, and publication."""

import http.client
import json
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Protocol
from typing import cast

from .config import ReleaseConfiguration
from .errors import InvalidArgumentsError
from .errors import PublicationError
from .errors import ReleaseMetadataError
from .errors import RustBaselineError
from .git import head_release_tag
from .metadata import commitizen_project_version
from .metadata import validate_cargo_workspace_versions
from .model import is_valid_release_version
from .process import CommandRunner


_CRATES_IO_TIMEOUT_SECONDS = 30
_HTTP_NOT_FOUND = 404
_WORKSPACE_VERSION_LINE = re.compile(r'^(version\s*=\s*")([^"]+)(".*)$')


class _UrlResponse(Protocol):
    """Response shape used from urllib's imprecisely typed opener."""

    def __enter__(self) -> "_UrlResponse": ...

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    def read(self) -> bytes: ...


def _sync_workspace_manifest_version(manifest_text: str, version: str) -> str:
    """Update [workspace.package].version in Cargo.toml when not already synchronized."""
    lines = manifest_text.splitlines(keepends=True)
    in_workspace_package = False
    updated = False
    output: list[str] = []
    for line in lines:
        header = line.split("#", maxsplit=1)[0].strip()
        if header.startswith("[") and header.endswith("]"):
            in_workspace_package = header == "[workspace.package]"
        elif in_workspace_package and not updated:
            match = _WORKSPACE_VERSION_LINE.match(line.rstrip("\r\n"))
            if match is not None:
                ending = line[len(line.rstrip("\r\n")) :]
                line = f"{match.group(1)}{version}{match.group(3)}{ending}"
                updated = True
        output.append(line)
    if not updated:
        raise ReleaseMetadataError("Could not locate version inside [workspace.package] in rust/Cargo.toml.")
    return "".join(output)


def prepare_rust_release(runner: CommandRunner, configuration: ReleaseConfiguration, version: str) -> None:
    """Synchronize rust/Cargo.toml workspace version and refresh rust/Cargo.lock."""
    if not configuration.has_rust_extension:
        raise PublicationError("This project does not include a Rust extension.")
    normalized = version.strip().removeprefix("v")
    if not is_valid_release_version(normalized):
        raise InvalidArgumentsError(f"Rust release preparation requires a valid SemVer2 version, got {version!r}.")
    manifest = configuration.rust_workspace_manifest
    try:
        current_text = manifest.read_text(encoding="utf-8")
        updated_text = _sync_workspace_manifest_version(current_text, normalized)
        if updated_text != current_text:
            manifest.write_text(updated_text, encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ReleaseMetadataError(f"Could not synchronize Rust workspace manifest {manifest}.") from error
    runner.run("cargo", "update", "--workspace", "--manifest-path", manifest)
    metadata_text = runner.require_output(
        "cargo",
        "metadata",
        "--locked",
        "--no-deps",
        "--format-version",
        "1",
        "--manifest-path",
        manifest,
    )
    validate_cargo_workspace_versions(metadata_text, normalized)


def package_rust(runner: CommandRunner, configuration: ReleaseConfiguration) -> None:
    """Package and verify the reusable Rust core crate."""
    if not configuration.has_rust_extension:
        raise PublicationError("This project does not include a Rust extension.")
    runner.run("cargo", "package", "--locked", "--manifest-path", configuration.rust_core_manifest)


def _fetch_crates_io_payload(crate_name: str, user_agent: str) -> object | None:
    """Fetch crates.io metadata JSON, returning None only on HTTP 404."""
    quoted_crate = urllib.parse.quote(crate_name, safe="")
    request = urllib.request.Request(
        f"https://crates.io/api/v1/crates/{quoted_crate}",
        headers={"User-Agent": user_agent},
    )
    try:
        response_context = cast(
            "_UrlResponse",
            urllib.request.urlopen(request, timeout=_CRATES_IO_TIMEOUT_SECONDS),  # noqa: S310
        )
        with response_context as response:
            return cast("object", json.loads(response.read()))
    except urllib.error.HTTPError as error:
        if error.code == _HTTP_NOT_FOUND:
            return None
        raise RustBaselineError(f"crates.io returned HTTP {error.code}.") from error
    except (
        urllib.error.URLError,
        TimeoutError,
        json.JSONDecodeError,
        UnicodeError,
        OSError,
        http.client.HTTPException,
    ) as error:
        raise RustBaselineError("crates.io did not return a valid baseline response.") from error


def _has_stable_baseline(crate_name: str, user_agent: str) -> bool:
    """Return whether crates.io reports a stable release for a crate."""
    payload = _fetch_crates_io_payload(crate_name, user_agent)
    if payload is None:
        return False
    if not isinstance(payload, dict):
        raise RustBaselineError("crates.io returned a non-object response.")
    crate = cast("dict[object, object]", payload).get("crate")
    if not isinstance(crate, dict):
        raise RustBaselineError("crates.io omitted the crate metadata object.")
    crate_metadata = cast("dict[object, object]", crate)
    if "max_stable_version" not in crate_metadata:
        raise RustBaselineError("crates.io omitted the stable-version field.")
    maximum_stable_version = crate_metadata["max_stable_version"]
    if maximum_stable_version is None:
        return False
    if not isinstance(maximum_stable_version, str) or not maximum_stable_version.strip():
        raise RustBaselineError("crates.io returned an invalid stable version.")
    return True


def check_rust_semver(runner: CommandRunner, configuration: ReleaseConfiguration) -> None:
    """Compare the core API with its latest stable crates.io release when one exists."""
    if not configuration.publishes_rust_package:
        raise PublicationError("This project is not configured to publish its Rust core crate.")
    user_agent = f"{configuration.package_name}-semver-check"
    if not _has_stable_baseline(configuration.rust_project_name, user_agent):
        print(f"Skipping Rust SemVer comparison: {configuration.rust_project_name} has no stable crates.io baseline.")
        return
    if shutil.which("cargo-semver-checks") is None:
        runner.run("cargo", "install", "cargo-semver-checks", "--locked")
    runner.run(
        "cargo",
        "semver-checks",
        "check-release",
        "--manifest-path",
        configuration.rust_core_manifest,
    )


@dataclass(frozen=True, slots=True)
class ValidatedRustRelease:
    """Proof that HEAD satisfies all preconditions for publishing the Rust core crate."""

    manifest: Path
    version: str


def validate_rust_publish_preconditions(
    runner: CommandRunner,
    configuration: ReleaseConfiguration,
) -> ValidatedRustRelease:
    """Require a configured public crate on a stable annotated tag matching Commitizen."""
    if not configuration.publishes_rust_package:
        raise PublicationError("This project is not configured to publish its Rust core crate.")
    tag = head_release_tag(runner)
    if tag is None:
        raise PublicationError("HEAD must sit on an annotated release tag before publishing to crates.io.")
    if tag.is_prerelease:
        raise PublicationError(f"Refusing to publish release candidate tag {tag.raw!r} to crates.io.")
    project_version = commitizen_project_version(runner)
    if tag.version != project_version:
        raise PublicationError(f"Tag {tag.raw!r} does not match Commitizen project version {project_version!r}.")
    return ValidatedRustRelease(manifest=configuration.rust_core_manifest, version=project_version)


def publish_validated_rust(runner: CommandRunner, release: ValidatedRustRelease) -> None:
    """Publish a previously validated Rust core release to crates.io."""
    runner.run(
        "cargo",
        "publish",
        "--locked",
        "--manifest-path",
        release.manifest,
    )


def publish_rust(runner: CommandRunner, configuration: ReleaseConfiguration) -> None:
    """Publish the configured Rust core from a validated stable tagged commit."""
    release = validate_rust_publish_preconditions(runner, configuration)
    publish_validated_rust(runner, release)
