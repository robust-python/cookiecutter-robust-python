"""Requested release values and their project-dependent validation rules."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .errors import InvalidArgumentsError


class BuildKind(Enum):
    """Distribution types produced by one build invocation."""

    WHEEL = "wheel"
    SDIST = "sdist"
    ALL = "all"

    @property
    def includes_wheel(self) -> bool:
        """Return whether this build includes a wheel."""
        return self in {BuildKind.WHEEL, BuildKind.ALL}

    @property
    def includes_sdist(self) -> bool:
        """Return whether this build includes a source distribution."""
        return self in {BuildKind.SDIST, BuildKind.ALL}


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

    @property
    def uses_manylinux(self) -> bool:
        """Return whether Maturin must build a manylinux wheel through Zig."""
        return self in {ReleaseTarget.LINUX_X86_64, ReleaseTarget.LINUX_AARCH64}


@dataclass(frozen=True, slots=True)
class BuildRequest:
    """Requested values for one release build cell."""

    kind: BuildKind
    output_directory: Path
    target: ReleaseTarget | None
    python_request: str | None

    def validate_for_project(self, *, has_rust_extension: bool) -> None:
        """Validate constraints that depend on the rendered project type."""
        if self.python_request == "":
            raise InvalidArgumentsError("A Python request must not be empty when provided.")
        if has_rust_extension and self.kind.includes_wheel and self.target is None:
            raise InvalidArgumentsError("Maturin wheel builds require an explicit supported --target.")
        if not has_rust_extension and self.target is not None:
            raise InvalidArgumentsError("Pure-Python builds do not accept --target.")
        if self.kind is BuildKind.SDIST and (self.target is not None or self.python_request is not None):
            raise InvalidArgumentsError("sdist builds do not accept --target or --python.")


@dataclass(frozen=True, slots=True)
class SmokeTestRequest:
    """Requested artifact and Python interpreter for one consumer test."""

    artifact: Path
    python_request: str


class TrustedPublishing(str, Enum):
    """Credential discovery policies accepted by uv publication."""

    AUTOMATIC = "automatic"
    ALWAYS = "always"
    NEVER = "never"
