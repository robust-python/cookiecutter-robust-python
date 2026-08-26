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
    ) -> str | None:
        """Run one command and return captured standard output when requested."""
        executable_name = str(executable)
        command = (executable_name, *(str(argument) for argument in arguments))
        try:
            completed = subprocess.run(
                command,
                check=True,
                cwd=self.working_directory,
                text=True,
                stdout=subprocess.PIPE if capture_output else None,
            )
        except OSError as error:
            raise CommandExecutionError(executable_name, detail=str(error)) from error
        except subprocess.CalledProcessError as error:
            raise CommandExecutionError(executable_name, exit_code=error.returncode) from error
        if not capture_output:
            return None
        return completed.stdout

    def require_output(self, executable: str | Path, *arguments: str | Path) -> str:
        """Run one command and require nonempty standard output."""
        output = self.run(executable, *arguments, capture_output=True)
        if output is None or not output.strip():
            raise CommandExecutionError(str(executable), detail="command returned empty standard output")
        return output.strip()
