"""Validated release values and their project-dependent contracts."""

import platform
import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .errors import GitReleaseError
from .errors import InvalidArgumentsError


SEMVER_VERSION_PATTERN = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-rc\.(0|[1-9]\d*))?$")
_TESTPYPI_PUBLISH_URL = "https://test.pypi.org/legacy/"


class ReleaseTarget(Enum):
    """Native wheel targets supported by generated CI workflows."""

    LINUX_X86_64 = "x86_64-unknown-linux-gnu"
    LINUX_AARCH64 = "aarch64-unknown-linux-gnu"
    MACOS_X86_64 = "x86_64-apple-darwin"
    MACOS_AARCH64 = "aarch64-apple-darwin"
    WINDOWS_X86_64 = "x86_64-pc-windows-msvc"

    @classmethod
    def parse_optional(cls, value: str | None) -> "ReleaseTarget | None":
        """Parse an optional release target at the command-line boundary."""
        if value is None:
            return None
        try:
            return cls(value)
        except ValueError as error:
            raise InvalidArgumentsError(f"Unsupported Maturin release target {value!r}.") from error

    @classmethod
    def for_current_host(cls) -> "ReleaseTarget":
        """Map the current host OS and architecture to a supported native wheel target."""
        system = platform.system().lower()
        machine = platform.machine().lower()
        mapping: dict[tuple[str, str], ReleaseTarget] = {
            ("linux", "x86_64"): cls.LINUX_X86_64,
            ("linux", "amd64"): cls.LINUX_X86_64,
            ("linux", "aarch64"): cls.LINUX_AARCH64,
            ("linux", "arm64"): cls.LINUX_AARCH64,
            ("darwin", "x86_64"): cls.MACOS_X86_64,
            ("darwin", "arm64"): cls.MACOS_AARCH64,
            ("windows", "amd64"): cls.WINDOWS_X86_64,
            ("windows", "x86_64"): cls.WINDOWS_X86_64,
        }
        target = mapping.get((system, machine))
        if target is None:
            raise InvalidArgumentsError(f"Unsupported host platform {system!r}/{machine!r} for native wheel builds.")
        return target

    @property
    def uses_manylinux(self) -> bool:
        """Return whether Maturin must build a manylinux wheel through Zig."""
        return self in {ReleaseTarget.LINUX_X86_64, ReleaseTarget.LINUX_AARCH64}

    @property
    def expected_platform_tokens(self) -> tuple[str, ...]:
        """Return wheel platform-tag substrings expected for this native target."""
        return {
            ReleaseTarget.LINUX_X86_64: ("manylinux", "x86_64"),
            ReleaseTarget.LINUX_AARCH64: ("manylinux", "aarch64"),
            ReleaseTarget.MACOS_X86_64: ("macosx", "x86_64"),
            ReleaseTarget.MACOS_AARCH64: ("macosx", "arm64"),
            ReleaseTarget.WINDOWS_X86_64: ("win_amd64",),
        }[self]


class PublishIndex(str, Enum):
    """Supported Python package index destinations."""

    PYPI = "pypi"
    TESTPYPI = "testpypi"

    @property
    def publish_url(self) -> str | None:
        """Return an explicit upload endpoint when targeting a non-default index."""
        if self is PublishIndex.TESTPYPI:
            return _TESTPYPI_PUBLISH_URL
        return None


class TrustedPublishing(str, Enum):
    """Credential discovery policies accepted by uv publication."""

    AUTOMATIC = "automatic"
    ALWAYS = "always"
    NEVER = "never"


class ReleaseTagKind(str, Enum):
    """Supported release tag classifications."""

    STABLE = "stable"
    RELEASE_CANDIDATE = "rc"


@dataclass(frozen=True, slots=True)
class ParsedReleaseTag:
    """Validated release tag and its SemVer version."""

    raw: str
    version: str
    kind: ReleaseTagKind

    @classmethod
    def parse(cls, tag: str) -> "ParsedReleaseTag":
        """Parse an annotated release tag of the form vX.Y.Z or vX.Y.Z-rc.N."""
        if not tag.startswith("v"):
            raise GitReleaseError(f"Release tag {tag!r} must start with 'v'.")
        version = tag.removeprefix("v")
        match = SEMVER_VERSION_PATTERN.fullmatch(version)
        if match is None:
            raise GitReleaseError(
                f"Release tag {tag!r} must match vX.Y.Z or vX.Y.Z-rc.N (prerelease identifiers other than rc are not supported)."
            )
        kind = ReleaseTagKind.RELEASE_CANDIDATE if match.group(4) is not None else ReleaseTagKind.STABLE
        return cls(raw=tag, version=version, kind=kind)

    @property
    def is_prerelease(self) -> bool:
        """Return whether the tag identifies a release candidate."""
        return self.kind is ReleaseTagKind.RELEASE_CANDIDATE


def is_valid_release_version(value: str) -> bool:
    """Return whether a version string matches supported SemVer2 release syntax."""
    return SEMVER_VERSION_PATTERN.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class WheelBuildRequest:
    """Requested inputs for building and smoke-testing one wheel."""

    output_directory: Path
    target: ReleaseTarget | None
    python_request: str | None
    smoke_pythons: tuple[str, ...] = ()

    def validate_for_project(self, *, has_rust_extension: bool) -> None:
        """Validate constraints that depend on the rendered project type."""
        if self.python_request == "":
            raise InvalidArgumentsError("A Python request must not be empty when provided.")
        if any(not version for version in self.smoke_pythons):
            raise InvalidArgumentsError("Smoke-test Python requests must not be empty.")
        if has_rust_extension and self.target is None:
            raise InvalidArgumentsError("Maturin wheel builds require an explicit supported --target.")
        if not has_rust_extension and self.target is not None:
            raise InvalidArgumentsError("Pure-Python wheel builds do not accept --target.")


@dataclass(frozen=True, slots=True)
class SdistBuildRequest:
    """Requested inputs for building and smoke-testing one source distribution."""

    output_directory: Path
    smoke_python: str | None = None

    def validate(self) -> None:
        """Validate explicit source-distribution inputs."""
        if self.smoke_python == "":
            raise InvalidArgumentsError("A smoke-test Python request must not be empty when provided.")


@dataclass(frozen=True, slots=True)
class ArtifactCheckRequest:
    """Requested artifact and Python interpreter for one consumer smoke test."""

    artifact: Path
    python_request: str


@dataclass(frozen=True, slots=True)
class BundleRequest:
    """Requested inputs for assembling one verified Python release bundle."""

    sdist_directory: Path
    wheels_directory: Path
    output_directory: Path
    expected_cases: tuple[str, ...]
    expected_sha: str | None = None

    def validate(self) -> None:
        """Reject empty or duplicate bundle expectations before touching the filesystem."""
        if not self.expected_cases:
            raise InvalidArgumentsError("At least one --expected-case is required to assemble a release bundle.")
        if any(not case or "/" in case or "\\" in case or case in {".", ".."} for case in self.expected_cases):
            raise InvalidArgumentsError("Expected wheel case identifiers must be simple directory names.")
        if len(set(self.expected_cases)) != len(self.expected_cases):
            raise InvalidArgumentsError("Expected wheel case identifiers must not contain duplicates.")
        if self.expected_sha == "":
            raise InvalidArgumentsError("Expected commit SHA must not be empty when provided.")
