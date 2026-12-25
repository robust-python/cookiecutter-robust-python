"""Rendered release configuration for the {{cookiecutter.package_name}} project."""

from dataclasses import dataclass
from pathlib import Path

from .errors import InvalidConfigurationError


@dataclass(frozen=True, slots=True)
class ReleaseConfiguration:
    """Project facts needed by the provider-neutral release commands."""

    repository_root: Path
    project_name: str
    package_name: str
    min_python: str
    max_python: str
    python_versions: tuple[str, ...]
    has_rust_extension: bool
    rust_python_abi: str
    publishes_rust_package: bool
    rust_project_name: str
    rust_workspace_manifest: Path
    rust_core_manifest: Path
    changelog: Path

    def __post_init__(self) -> None:
        """Reject internally inconsistent rendered configuration."""
        if not self.repository_root.is_absolute():
            raise InvalidConfigurationError("The release repository root must be absolute.")
        if not self.project_name:
            raise InvalidConfigurationError("The Python distribution project name must not be empty.")
        if not self.package_name.isidentifier():
            raise InvalidConfigurationError(f"Invalid Python package name {self.package_name!r}.")
        if not self.min_python or not self.max_python:
            raise InvalidConfigurationError("Configured Python version bounds must not be empty.")
        if not self.python_versions:
            raise InvalidConfigurationError("Configured Python versions must not be empty.")
        if self.rust_python_abi not in {"abi3", "cpython"}:
            raise InvalidConfigurationError(f"Unsupported rust_python_abi {self.rust_python_abi!r}.")
        if self.publishes_rust_package and not self.has_rust_extension:
            raise InvalidConfigurationError("A project without a Rust extension cannot publish a Rust core crate.")

    @property
    def abi3_smoke_pythons(self) -> tuple[str, ...]:
        """Return deduplicated minimum and maximum interpreters for abi3 smoke tests."""
        if self.min_python == self.max_python:
            return (self.min_python,)
        return (self.min_python, self.max_python)


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CONFIGURATION = ReleaseConfiguration(
    repository_root=REPOSITORY_ROOT,
    project_name="{{cookiecutter.project_name}}",
    package_name="{{cookiecutter.package_name}}",
    min_python="{{cookiecutter.min_python_version}}",
    max_python="{{cookiecutter.max_python_version}}",
    python_versions=(
{%- for version in cookiecutter.python_versions %}
        "{{ version }}",
{%- endfor %}
    ),
    has_rust_extension={{ "True" if cookiecutter.add_rust_extension else "False" }},
    rust_python_abi="{{cookiecutter.rust_python_abi}}",
    publishes_rust_package={{ "True" if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package else "False" }},
    rust_project_name="{{cookiecutter.rust_project_name}}",
    rust_workspace_manifest=REPOSITORY_ROOT / "rust" / "Cargo.toml",
    rust_core_manifest=REPOSITORY_ROOT / "rust" / "core" / "Cargo.toml",
    changelog=REPOSITORY_ROOT / "CHANGELOG.md",
)
