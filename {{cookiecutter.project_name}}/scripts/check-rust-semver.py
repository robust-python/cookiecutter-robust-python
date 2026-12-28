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
from types import TracebackType
from typing import Protocol
from typing import cast


REPO_ROOT: Path = Path(__file__).resolve().parent.parent
RUST_CORE_MANIFEST: Path = REPO_ROOT / "rust" / "core" / "Cargo.toml"
CRATE_NAME: str = "{{cookiecutter.rust_project_name}}"
USER_AGENT: str = "{{cookiecutter.package_name}}-semver-check"
_CRATES_IO_TIMEOUT_SECONDS: int = 30
_HTTP_NOT_FOUND: int = 404


class RustSemverError(Exception):
    """Raised when crates.io cannot provide a trustworthy baseline or cargo fails."""


class _UrlResponse(Protocol):
    """Response shape used from urllib's imprecisely typed opener."""

    def __enter__(self) -> "_UrlResponse": ...

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    def read(self) -> bytes: ...


def _fetch_crates_io_payload(crate_name: str, user_agent: str) -> object | None:
    """Fetch crates.io metadata JSON, returning None only on HTTP 404."""
    quoted = urllib.parse.quote(crate_name, safe="")
    request = urllib.request.Request(
        f"https://crates.io/api/v1/crates/{quoted}",
        headers={"User-Agent": user_agent},
    )
    try:
        response_ctx = cast(
            "_UrlResponse",
            urllib.request.urlopen(request, timeout=_CRATES_IO_TIMEOUT_SECONDS),  # noqa: S310
        )
        with response_ctx as response:
            return cast("object", json.loads(response.read()))
    except urllib.error.HTTPError as error:
        status_code = error.code
        error.close()
        if status_code == _HTTP_NOT_FOUND:
            return None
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


def has_stable_baseline(crate_name: str = CRATE_NAME, user_agent: str = USER_AGENT) -> bool:
    """Return whether crates.io reports a stable release for crate_name."""
    payload = _fetch_crates_io_payload(crate_name, user_agent)
    if payload is None:
        return False
    if not isinstance(payload, dict):
        raise RustSemverError("crates.io returned a non-object response.")
    crate = cast("dict[object, object]", payload).get("crate")
    if not isinstance(crate, dict):
        raise RustSemverError("crates.io omitted the crate metadata object.")
    metadata = cast("dict[object, object]", crate)
    if "max_stable_version" not in metadata:
        raise RustSemverError("crates.io omitted the stable-version field.")
    version = metadata["max_stable_version"]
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
    parser = argparse.ArgumentParser(
        prog="check-rust-semver.py",
        description="Compare the public Rust core crate API against its latest stable crates.io release.",
    )
    _ = parser.parse_args(list(argv) if argv is not None else None)
    try:
        check_rust_semver()
    except RustSemverError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
