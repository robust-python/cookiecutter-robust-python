"""Rendered release configuration for the {{cookiecutter.package_name}} project."""

from dataclasses import dataclass
from pathlib import Path

from .errors import InvalidConfigurationError


@dataclass(frozen=True, slots=True)
class ReleaseConfiguration:
    """Project facts needed by the provider-neutral release commands."""

    repository_root: Path
    package_name: str
    default_python: str
    has_rust_extension: bool
    publishes_rust_package: bool
    rust_project_name: str
    rust_workspace_manifest: Path
    rust_core_manifest: Path
    changelog: Path

    def __post_init__(self) -> None:
        """Reject internally inconsistent rendered configuration."""
        if not self.repository_root.is_absolute():
            raise InvalidConfigurationError("The release repository root must be absolute.")
        if not self.package_name.isidentifier():
            raise InvalidConfigurationError(f"Invalid Python package name {self.package_name!r}.")
        if not self.default_python:
            raise InvalidConfigurationError("The default Python request must not be empty.")
        if self.publishes_rust_package and not self.has_rust_extension:
            raise InvalidConfigurationError("A project without a Rust extension cannot publish a Rust core crate.")


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CONFIGURATION = ReleaseConfiguration(
    repository_root=REPOSITORY_ROOT,
    package_name="{{cookiecutter.package_name}}",
    default_python="{{cookiecutter.max_python_version}}",
    has_rust_extension={{ "True" if cookiecutter.add_rust_extension else "False" }},
    publishes_rust_package={{ "True" if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package else "False" }},
    rust_project_name="{{cookiecutter.rust_project_name}}",
    rust_workspace_manifest=REPOSITORY_ROOT / "rust" / "Cargo.toml",
    rust_core_manifest=REPOSITORY_ROOT / "rust" / "core" / "Cargo.toml",
    changelog=REPOSITORY_ROOT / "CHANGELOG.md",
)
