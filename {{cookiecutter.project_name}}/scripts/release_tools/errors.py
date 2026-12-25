"""Explicit failures raised by release tooling."""


class ReleaseToolError(Exception):
    """Base class for an expected release-tool failure."""


class InvalidArgumentsError(ReleaseToolError):
    """Raised when command-line arguments violate a command contract."""


class InvalidConfigurationError(ReleaseToolError):
    """Raised when project release configuration is internally inconsistent."""


class CommandExecutionError(ReleaseToolError):
    """Raised when an invoked development tool fails."""

    def __init__(self, executable: str, *, exit_code: int | None = None, detail: str | None = None) -> None:
        """Describe a tool failure without recording potentially sensitive arguments."""
        self.executable: str = executable
        self.exit_code: int | None = exit_code
        message = f"Could not run {executable!r}"
        if exit_code is not None:
            message = f"{executable!r} failed with exit code {exit_code}"
        if detail is not None:
            message = f"{message}: {detail}"
        super().__init__(f"{message}.")


class ReleaseMetadataError(ReleaseToolError):
    """Raised when release metadata is missing, malformed, or inconsistent."""


class GitReleaseError(ReleaseToolError):
    """Raised when Git state does not identify a valid release commit."""


class ArtifactError(ReleaseToolError):
    """Raised when a release artifact cannot be built, verified, or bundled."""


class PublicationError(ReleaseToolError):
    """Raised when publication inputs or project policy are invalid."""


class RustBaselineError(ReleaseToolError):
    """Raised when crates.io cannot provide a trustworthy SemVer baseline."""
