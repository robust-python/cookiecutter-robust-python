"""Subprocess boundary for release tooling."""

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .errors import CommandExecutionError


def _windows_pathext() -> tuple[str, ...]:
    """Return normalized Windows PATHEXT suffixes in search order."""
    raw = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD")
    extensions = tuple(extension.strip() for extension in raw.split(os.pathsep) if extension.strip())
    return extensions or (".COM", ".EXE", ".BAT", ".CMD")


def _resolve_tool_in_bin_dir(bin_dir: Path, tool: str) -> Path | None:
    """Locate one executable strictly inside bin_dir without consulting CWD or PATH."""
    if not bin_dir.is_dir():
        return None
    if os.name != "nt":
        candidate = bin_dir / tool
        return candidate if candidate.is_file() and os.access(candidate, os.X_OK) else None
    extensions = tuple(extension.lower() for extension in _windows_pathext())
    entries_by_lower = {entry.name.lower(): entry for entry in bin_dir.iterdir() if entry.is_file()}
    tool_lower = tool.lower()
    search_names = (
        [tool_lower, *(f"{tool_lower}{extension}" for extension in extensions)]
        if Path(tool).suffix.lower() in extensions
        else [f"{tool_lower}{extension}" for extension in extensions]
    )
    for name in search_names:
        match = entries_by_lower.get(name)
        if match is not None:
            return match
    return None


@dataclass(frozen=True, slots=True)
class CommandRunner:
    """Run development tools from a fixed repository root."""

    working_directory: Path
    dev_tool_bin_dir: Path | None = None

    @classmethod
    def for_current_environment(cls, working_directory: Path) -> "CommandRunner":
        """Create a runner that resolves dev tools from the active virtual environment."""
        bin_dir = Path(sys.executable).parent.absolute() if sys.prefix != sys.base_prefix and sys.executable else None
        return cls(working_directory=working_directory, dev_tool_bin_dir=bin_dir)

    def _dev_tool_invocation(
        self,
        tool: str,
        arguments: tuple[str | Path, ...],
    ) -> tuple[str | Path, tuple[str | Path, ...]]:
        """Resolve a dev-group tool inside the active venv, or via uv run outside a venv."""
        if self.dev_tool_bin_dir is not None:
            bin_dir = self.dev_tool_bin_dir.absolute()
            resolved = _resolve_tool_in_bin_dir(bin_dir, tool)
            if resolved is None:
                raise CommandExecutionError(
                    tool,
                    detail=f"dev tool not found in active virtual environment directory {bin_dir}",
                )
            return resolved, arguments
        return "uv", ("run", "--locked", "--only-group", "dev", tool, *arguments)

    def run(
        self,
        executable: str | Path,
        *arguments: str | Path,
        capture_output: bool = False,
        cwd: Path | None = None,
    ) -> str | None:
        """Run one command and return UTF-8 standard output when requested."""
        executable_name = str(executable)
        command = (executable_name, *(str(argument) for argument in arguments))
        try:
            completed = subprocess.run(
                command,
                check=True,
                cwd=cwd or self.working_directory,
                text=True,
                encoding="utf-8",
                stdout=subprocess.PIPE if capture_output else None,
            )
        except OSError as error:
            raise CommandExecutionError(executable_name, detail=str(error)) from error
        except UnicodeError as error:
            raise CommandExecutionError(executable_name, detail="command output was not valid UTF-8") from error
        except subprocess.CalledProcessError as error:
            raise CommandExecutionError(executable_name, exit_code=error.returncode) from error
        if not capture_output:
            return None
        return completed.stdout

    def require_output(
        self,
        executable: str | Path,
        *arguments: str | Path,
        cwd: Path | None = None,
    ) -> str:
        """Run one command and require nonempty standard output."""
        output = self.run(executable, *arguments, capture_output=True, cwd=cwd)
        if output is None or not output.strip():
            raise CommandExecutionError(str(executable), detail="command returned empty standard output")
        return output.strip()

    def run_dev_tool(
        self,
        tool: str,
        *arguments: str | Path,
        capture_output: bool = False,
        cwd: Path | None = None,
    ) -> str | None:
        """Run one locked dev-group tool from the active venv or via uv run."""
        executable, resolved_arguments = self._dev_tool_invocation(tool, arguments)
        return self.run(
            executable,
            *resolved_arguments,
            capture_output=capture_output,
            cwd=cwd,
        )

    def require_dev_tool_output(
        self,
        tool: str,
        *arguments: str | Path,
        cwd: Path | None = None,
    ) -> str:
        """Run one locked dev-group tool and require nonempty UTF-8 standard output."""
        executable, resolved_arguments = self._dev_tool_invocation(tool, arguments)
        return self.require_output(
            executable,
            *resolved_arguments,
            cwd=cwd,
        )
