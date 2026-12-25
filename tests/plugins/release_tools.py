"""Fixtures for rendered release-tool packages."""

import importlib
import importlib.util
import io
import sys
import tarfile
from collections.abc import Callable
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest


@dataclass(frozen=True)
class RenderedReleaseTools:
    """Modules loaded from one rendered release-tools package."""

    artifacts: ModuleType
    build: ModuleType
    bundle: ModuleType
    cli: ModuleType
    config: ModuleType
    errors: ModuleType
    git: ModuleType
    metadata: ModuleType
    model: ModuleType
    process: ModuleType
    publication: ModuleType
    rust: ModuleType | None
    smoke: ModuleType


def write_valid_sdist(path: Path, *, root_name: str = "example-1.2.3") -> None:
    """Create a minimal valid .tar.gz source distribution archive."""
    with tarfile.open(path, mode="w:gz") as archive:
        payload = b"[project]\nname = 'example'\nversion = '1.2.3'\n"
        info = tarfile.TarInfo(name=f"{root_name}/pyproject.toml")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))


class RecordingRunner:
    """Record release-tool commands and return configured outputs."""

    def __init__(
        self,
        outputs: list[str] | None = None,
        *,
        failing_prefixes: tuple[tuple[str, ...], ...] = (),
        error_type: type[Exception] | None = None,
    ) -> None:
        """Create a recorder with outputs consumed in call order."""
        self.outputs: list[str] = list(outputs or [])
        self.failing_prefixes: tuple[tuple[str, ...], ...] = failing_prefixes
        self.error_type: type[Exception] = error_type or RuntimeError
        self.calls: list[tuple[str | Path, ...]] = []
        self.cwds: list[Path | None] = []

    def _maybe_fail(self, arguments: tuple[str | Path, ...]) -> None:
        normalized = tuple(str(arg) for arg in arguments)
        for prefix in self.failing_prefixes:
            if normalized[: len(prefix)] == prefix:
                raise self.error_type(normalized[0])

    def run(self, *arguments: str | Path, **options: object) -> str | None:
        self.calls.append(arguments)
        cwd = options.get("cwd")
        self.cwds.append(cwd if isinstance(cwd, Path) else None)
        self._maybe_fail(arguments)
        if options.get("capture_output"):
            return self.outputs.pop(0) if self.outputs else ""
        return None

    def require_output(self, *arguments: str | Path, **options: object) -> str:
        self.calls.append(arguments)
        cwd = options.get("cwd")
        self.cwds.append(cwd if isinstance(cwd, Path) else None)
        self._maybe_fail(arguments)
        if not self.outputs:
            raise AssertionError(f"No output configured for {arguments!r}")
        return self.outputs.pop(0)

    def run_dev_tool(self, tool: str, *arguments: str | Path, **options: object) -> str | None:
        return self.run(
            "uv",
            "run",
            "--locked",
            "--no-install-project",
            "--only-group",
            "dev",
            tool,
            *arguments,
            **options,
        )

    def require_dev_tool_output(self, tool: str, *arguments: str | Path, **options: object) -> str:
        return self.require_output(
            "uv",
            "run",
            "--locked",
            "--no-install-project",
            "--only-group",
            "dev",
            tool,
            *arguments,
            **options,
        )


class ArtifactBuildingRunner(RecordingRunner):
    """Record commands while materializing the requested fake distributions."""

    def __init__(
        self,
        outputs: list[str] | None = None,
        *,
        wheel_abi: str = "abi3",
        wheel_python_tag: str = "cp310",
    ) -> None:
        """Create a runner that materializes wheels matching the configured ABI and Python tags."""
        super().__init__(outputs)
        self.wheel_abi: str = wheel_abi
        self.wheel_python_tag: str = wheel_python_tag

    def run(self, *arguments: str | Path, **options: object) -> str | None:
        result = super().run(*arguments, **options)
        command = tuple(str(argument) for argument in arguments)
        if command[:3] == ("uv", "build", "--wheel"):
            output = Path(command[command.index("--out-dir") + 1])
            _ = (output / "example-1.2.3-py3-none-any.whl").write_bytes(b"wheel")
        elif command[:3] == ("uv", "build", "--sdist"):
            output = Path(command[command.index("--out-dir") + 1])
            write_valid_sdist(output / "example-1.2.3.tar.gz")
        elif "maturin" in command and "build" in command:
            output = Path(command[command.index("--out") + 1])
            target = command[command.index("--target") + 1]
            platform_tag = {
                "x86_64-unknown-linux-gnu": "manylinux_2_17_x86_64.manylinux2014_x86_64",
                "aarch64-unknown-linux-gnu": "manylinux_2_17_aarch64.manylinux2014_aarch64",
                "x86_64-apple-darwin": "macosx_10_12_x86_64",
                "aarch64-apple-darwin": "macosx_11_0_arm64",
                "x86_64-pc-windows-msvc": "win_amd64",
            }[target]
            wheel_name = f"example-1.2.3-{self.wheel_python_tag}-{self.wheel_abi}-{platform_tag}.whl"
            _ = (output / wheel_name).write_bytes(b"wheel")
        elif "maturin" in command and "sdist" in command:
            output = Path(command[command.index("--out") + 1])
            write_valid_sdist(output / "example-1.2.3.tar.gz")
        return result


class SymlinkLoopPath(type(Path())):
    """Path double whose resolution reports a symbolic-link loop."""

    def resolve(self, strict: bool = False) -> Path:
        del strict
        raise RuntimeError("symbolic-link loop")


@pytest.fixture
def release_tools(robust_demo: Path) -> Iterator[RenderedReleaseTools]:
    """Load release-tool modules from one rendered project."""
    package_name = f"_rendered_release_tools_{robust_demo.parent.name}"
    package_path = robust_demo / "scripts" / "release_tools"
    spec = importlib.util.spec_from_file_location(
        package_name,
        package_path / "__init__.py",
        submodule_search_locations=[str(package_path)],
    )
    assert spec is not None
    assert spec.loader is not None
    package = importlib.util.module_from_spec(spec)
    sys.modules[package_name] = package
    try:
        spec.loader.exec_module(package)
        rust_module = importlib.import_module(f"{package_name}.rust") if (package_path / "rust.py").is_file() else None
        yield RenderedReleaseTools(
            artifacts=importlib.import_module(f"{package_name}.artifacts"),
            build=importlib.import_module(f"{package_name}.build"),
            bundle=importlib.import_module(f"{package_name}.bundle"),
            cli=importlib.import_module(f"{package_name}.cli"),
            config=importlib.import_module(f"{package_name}.config"),
            errors=importlib.import_module(f"{package_name}.errors"),
            git=importlib.import_module(f"{package_name}.git"),
            metadata=importlib.import_module(f"{package_name}.metadata"),
            model=importlib.import_module(f"{package_name}.model"),
            process=importlib.import_module(f"{package_name}.process"),
            publication=importlib.import_module(f"{package_name}.publication"),
            rust=rust_module,
            smoke=importlib.import_module(f"{package_name}.smoke"),
        )
    finally:
        for imported_name in tuple(sys.modules):
            if imported_name == package_name or imported_name.startswith(f"{package_name}."):
                del sys.modules[imported_name]


@pytest.fixture
def release_configuration_factory(
    release_tools: RenderedReleaseTools,
) -> Callable[..., object]:
    """Construct rendered release configurations with controlled project facts."""

    def create(repository: Path, **changes: object) -> object:
        values: dict[str, object] = {
            "repository_root": repository.resolve(),
            "project_name": "example",
            "package_name": "example_package",
            "min_python": "3.10",
            "max_python": "3.14",
            "python_versions": ("3.10", "3.11", "3.12", "3.13", "3.14"),
            "has_rust_extension": False,
            "rust_python_abi": "abi3",
            "publishes_rust_package": False,
            "rust_project_name": "example-core",
            "rust_workspace_manifest": repository / "rust" / "Cargo.toml",
            "rust_core_manifest": repository / "rust" / "core" / "Cargo.toml",
            "changelog": repository / "CHANGELOG.md",
        }
        values.update(changes)
        return release_tools.config.ReleaseConfiguration(**values)

    return create
