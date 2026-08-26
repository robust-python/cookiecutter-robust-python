"""Rust API compatibility checks for publishable core crates."""

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from types import TracebackType
from typing import Protocol
from typing import cast

from .config import ReleaseConfiguration
from .errors import PublicationError
from .errors import RustBaselineError
from .process import CommandRunner


_CRATES_IO_TIMEOUT_SECONDS = 30
_HTTP_NOT_FOUND = 404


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


def _has_stable_baseline(crate_name: str, user_agent: str) -> bool:
    """Return whether crates.io reports a stable release for a crate."""
    url = f"https://crates.io/api/v1/crates/{urllib.parse.quote(crate_name, safe='')}"
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})  # noqa: S310
    try:
        response_context = cast(
            "_UrlResponse",
            urllib.request.urlopen(request, timeout=_CRATES_IO_TIMEOUT_SECONDS),  # noqa: S310
        )
        with response_context as response:
            payload = cast("object", json.loads(response.read()))
    except urllib.error.HTTPError as error:
        if error.code == _HTTP_NOT_FOUND:
            return False
        raise RustBaselineError(f"crates.io returned HTTP {error.code}.") from error
    except (
        urllib.error.URLError,
        TimeoutError,
        json.JSONDecodeError,
        UnicodeError,
        OSError,
        http.client.HTTPException,
    ) as error:
        raise RustBaselineError("crates.io did not return a valid baseline response.") from error
    if not isinstance(payload, dict):
        raise RustBaselineError("crates.io returned a non-object response.")
    crate = cast("dict[object, object]", payload).get("crate")
    if not isinstance(crate, dict):
        raise RustBaselineError("crates.io omitted the crate metadata object.")
    crate_metadata = cast("dict[object, object]", crate)
    if "max_stable_version" not in crate_metadata:
        raise RustBaselineError("crates.io omitted the stable-version field.")
    maximum_stable_version = crate_metadata["max_stable_version"]
    if maximum_stable_version is None:
        return False
    if not isinstance(maximum_stable_version, str) or not maximum_stable_version.strip():
        raise RustBaselineError("crates.io returned an invalid stable version.")
    return True


def check_rust_semver(runner: CommandRunner, configuration: ReleaseConfiguration) -> None:
    """Compare the core API with its latest stable crates.io release when one exists."""
    if not configuration.publishes_rust_package:
        raise PublicationError("This project is not configured to publish its Rust core crate.")
    user_agent = f"{configuration.package_name}-semver-check"
    if not _has_stable_baseline(configuration.rust_project_name, user_agent):
        print(f"Skipping Rust SemVer comparison: {configuration.rust_project_name} has no stable crates.io baseline.")
        return
    runner.run("cargo", "install", "cargo-semver-checks", "--locked")
    runner.run(
        "cargo",
        "semver-checks",
        "check-release",
        "--manifest-path",
        configuration.rust_core_manifest,
    )
