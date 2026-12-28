"""Compare the public Rust core crate API against its latest stable crates.io release."""

import argparse
import http.client
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import IO
from typing import cast


REPO_ROOT: Path = Path(__file__).resolve().parent.parent
RUST_CORE_MANIFEST: Path = REPO_ROOT / "rust" / "core" / "Cargo.toml"
CRATE_NAME: str = "{{cookiecutter.rust_project_name}}"
USER_AGENT: str = "{{cookiecutter.package_name}}-semver-check"
_CRATES_IO_TIMEOUT_SECONDS: int = 30
_HTTP_NOT_FOUND: int = 404


class RustSemverError(Exception):
    """Raised when crates.io cannot provide a trustworthy baseline or cargo fails."""


def has_stable_baseline(crate_name: str = CRATE_NAME, user_agent: str = USER_AGENT) -> bool:
    """Return whether crates.io reports a stable release for crate_name (False on HTTP 404 or null)."""
    quoted = urllib.parse.quote(crate_name, safe="")
    request = urllib.request.Request(
        f"https://crates.io/api/v1/crates/{quoted}",
        headers={"User-Agent": user_agent},
    )
    try:
        with cast(
            "IO[bytes]",
            urllib.request.urlopen(request, timeout=_CRATES_IO_TIMEOUT_SECONDS),  # noqa: S310
        ) as response:
            payload = cast("object", json.load(response))
    except urllib.error.HTTPError as error:
        status_code = error.code
        error.close()
        if status_code == _HTTP_NOT_FOUND:
            return False
        raise RustSemverError(f"crates.io returned HTTP {status_code}.") from error
    except (
        urllib.error.URLError,
        TimeoutError,
        json.JSONDecodeError,
        UnicodeError,
        OSError,
        http.client.HTTPException,
    ) as error:
        raise RustSemverError("crates.io did not return a valid baseline response.") from error

    if not isinstance(payload, dict):
        raise RustSemverError("crates.io returned a non-object response.")
    crate = cast("dict[object, object]", payload).get("crate")
    if not isinstance(crate, dict) or "max_stable_version" not in crate:
        raise RustSemverError("crates.io omitted crate stable-version metadata.")
    version = cast("dict[object, object]", crate)["max_stable_version"]
    if version is None:
        return False
    if not isinstance(version, str) or not version.strip():
        raise RustSemverError("crates.io returned an invalid stable version.")
    return True


def check_rust_semver() -> None:
    """Run cargo-semver-checks against crates.io when a stable baseline exists."""
    if not has_stable_baseline():
        print(f"Skipping Rust SemVer comparison: {CRATE_NAME} has no stable crates.io baseline.")
        return
    try:
        if shutil.which("cargo-semver-checks") is None:
            _ = subprocess.run(("cargo", "install", "cargo-semver-checks", "--locked"), cwd=REPO_ROOT, check=True)
        _ = subprocess.run(
            ("cargo", "semver-checks", "check-release", "--manifest-path", str(RUST_CORE_MANIFEST)),
            cwd=REPO_ROOT,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        raise RustSemverError(f"cargo semver-checks failed: {error}.") from error


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments, run the Rust SemVer check, and return a process exit code."""
    parser = argparse.ArgumentParser(prog="check-rust-semver.py", description=__doc__)
    _ = parser.parse_args(list(argv) if argv is not None else None)
    try:
        check_rust_semver()
    except RustSemverError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
