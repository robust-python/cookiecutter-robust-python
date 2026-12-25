"""Subprocess boundary for release tooling."""

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .errors import CommandExecutionError


@dataclass(frozen=True, slots=True)
class CommandRunner:
    """Run development tools from a fixed repository root."""

    working_directory: Path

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
        """Run one locked dev-group tool without building or installing the workspace project."""
        return self.run(
            "uv",
            "run",
            "--locked",
            "--no-install-project",
            "--only-group",
            "dev",
            tool,
            *arguments,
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
        return self.require_output(
            "uv",
            "run",
            "--locked",
            "--no-install-project",
            "--only-group",
            "dev",
            tool,
            *arguments,
            cwd=cwd,
        )
