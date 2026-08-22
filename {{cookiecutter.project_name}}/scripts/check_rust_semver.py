"""Check the public Rust API against its latest stable crates.io release."""

import json
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


_CRATE_NAME: str = "{{ cookiecutter.rust_project_name }}"
_MANIFEST: Path = Path(__file__).parents[1] / "rust" / "core" / "Cargo.toml"
_CRATES_IO_TIMEOUT_SECONDS: int = 30


class CratesIoResponseError(RuntimeError):
    """Raised when crates.io cannot provide a trustworthy baseline response."""


def _has_stable_baseline(crate_name: str) -> bool:
    """Return whether crates.io reports a stable release for a crate."""
    url: str = f"https://crates.io/api/v1/crates/{urllib.parse.quote(crate_name, safe='')}"
    request: urllib.request.Request = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": "{{ cookiecutter.project_name }}-semver-check"},
    )
    try:
        with urllib.request.urlopen(request, timeout=_CRATES_IO_TIMEOUT_SECONDS) as response:  # noqa: S310
            payload: object = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise CratesIoResponseError(f"crates.io returned HTTP {error.code}.") from error
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise CratesIoResponseError("crates.io did not return a valid baseline response.") from error
    if not isinstance(payload, dict):
        raise CratesIoResponseError("crates.io returned a non-object response.")
    crate: object = payload.get("crate")
    if not isinstance(crate, dict) or "max_stable_version" not in crate:
        raise CratesIoResponseError("crates.io omitted the stable-version field.")
    maximum_stable_version: object = crate["max_stable_version"]
    if maximum_stable_version is None:
        return False
    if not isinstance(maximum_stable_version, str) or not maximum_stable_version.strip():
        raise CratesIoResponseError("crates.io returned an invalid stable version.")
    return True


def main() -> int:
    """Run cargo-semver-checks when a published stable baseline exists."""
    if not _has_stable_baseline(_CRATE_NAME):
        print(f"Skipping Rust SemVer comparison: {_CRATE_NAME} has no stable crates.io baseline.")
        return 0
    subprocess.run(
        [
            "cargo",
            "semver-checks",
            "check-release",
            "--manifest-path",
            str(_MANIFEST),
        ],
        cwd=_MANIFEST.parents[2],
        check=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
