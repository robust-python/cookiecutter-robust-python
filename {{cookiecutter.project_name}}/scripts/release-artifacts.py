"""Build, consumer-smoke-test, bundle, and publish Python release distributions."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator
from collections.abc import Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import cast


REPO_ROOT: Path = Path(__file__).resolve().parent.parent
PROJECT_NAME: str = "{{cookiecutter.project_name}}"
PACKAGE_NAME: str = "{{cookiecutter.package_name}}"
MIN_PYTHON: str = "{{cookiecutter.min_python_version}}"
MAX_PYTHON: str = "{{cookiecutter.max_python_version}}"
ADD_RUST_EXTENSION: bool = {{"True" if cookiecutter.add_rust_extension else "False"}}
RUST_PYTHON_ABI: str = "{{cookiecutter.rust_python_abi}}"
_MANYLINUX_POLICY: str = "2014"

_NORMALIZE_SEP: re.Pattern[str] = re.compile(r"[-_.]+")
_SEMVER_RE: re.Pattern[str] = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-rc\.(0|[1-9]\d*))?$")
_PRERELEASE_RE: re.Pattern[str] = re.compile(r"(?:a|b|rc|dev|alpha|beta)[._-]?\d+", re.IGNORECASE)
_TESTPYPI_URL: str = "https://test.pypi.org/legacy/"
_SHA256_CHUNK_SIZE: int = 65536
_CLEANUP_RETRIES: int = 5
_CLEANUP_DELAY_SECONDS: float = 0.2


class ArtifactError(Exception):
    """Raised when building, verifying, bundling, or publishing a distribution fails."""


def _tool(name: str) -> str:
    """Resolve a dev tool from the active virtual environment without escaping to ambient PATH."""
    if sys.executable:
        bin_dir = Path(sys.executable).parent.absolute()
        candidate = bin_dir / (f"{name}.exe" if os.name == "nt" else name)
        if candidate.is_file() and (os.name == "nt" or os.access(candidate, os.X_OK)):
            return str(candidate)
        if sys.prefix != sys.base_prefix:
            raise ArtifactError(f"Required dev tool {name!r} was not found in active virtual environment {bin_dir}.")
    return name


def _run(*command: str | Path, capture: bool = False, cwd: Path | None = None) -> str:
    """Run one subprocess and translate failures cleanly without leaking trailing arguments."""
    argv = tuple(str(part) for part in command)
    try:
        completed = subprocess.run(
            argv,
            check=True,
            cwd=cwd or REPO_ROOT,
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE if capture else None,
        )
    except OSError as error:
        raise ArtifactError(f"Could not run {argv[0]!r}: {error}.") from error
    except UnicodeError as error:
        raise ArtifactError(f"Command {argv[0]!r} produced invalid UTF-8 output.") from error
    except subprocess.CalledProcessError as error:
        raise ArtifactError(f"Command {argv[0]!r} failed with exit code {error.returncode}.") from error
    return completed.stdout if capture else ""


def _ensure_empty_output_dir(path: Path) -> Path:
    """Require an output path not to be an existing file or contain non-gitignore entries."""
    try:
        resolved = path.resolve()
        if resolved.exists():
            if not resolved.is_dir():
                raise ArtifactError(f"Release output path {resolved} exists and is not a directory.")
            existing = sorted(entry.name for entry in resolved.iterdir() if entry.name != ".gitignore")
            if existing:
                raise ArtifactError(f"Release output directory {resolved} already contains entries: {existing!r}.")
    except OSError as error:
        raise ArtifactError(f"Could not inspect release output directory {path}: {error}.") from error
    return resolved


def _prepare_output_dir(path: Path) -> Path:
    """Validate an empty output directory and create it."""
    output_dir = _ensure_empty_output_dir(path)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ArtifactError(f"Could not prepare release output directory {output_dir}: {error}.") from error
    return output_dir


def _single_distribution(directory: Path, *, suffix: str) -> Path:
    """Require directory to exist and contain exactly one distribution ending with suffix."""
    try:
        if not directory.is_dir():
            raise ArtifactError(f"Expected artifact directory {directory} does not exist.")
        entries = sorted(entry for entry in directory.iterdir() if entry.name != ".gitignore")
    except OSError as error:
        raise ArtifactError(f"Could not inspect artifact directory {directory}: {error}.") from error
    if len(entries) != 1 or not entries[0].is_file() or not entries[0].name.endswith(suffix):
        raise ArtifactError(
            f"Expected exactly one {suffix!r} artifact in {directory}, found {[entry.name for entry in entries]!r}."
        )
    return entries[0]


def _normalize_name(name: str) -> str:
    """Normalize a distribution name per PEP 503."""
    return _NORMALIZE_SEP.sub("-", name).lower()


def _parse_distribution_filename(path: Path) -> tuple[str, str]:
    """Extract normalized distribution name and PEP 440 version from a wheel or sdist name."""
    name = path.name
    if name.endswith(".whl"):
        parts = name.removesuffix(".whl").split("-")
        if len(parts) not in {5, 6} or any(not part for part in parts):
            raise ArtifactError(f"Invalid wheel filename {name!r}.")
        if len(parts) == 6 and not parts[2][0].isdigit():
            raise ArtifactError(f"Invalid wheel build tag in filename {name!r}.")
        return _normalize_name(parts[0]), parts[1]
    if name.endswith(".tar.gz"):
        stem = name.removesuffix(".tar.gz")
        if "-" not in stem:
            raise ArtifactError(f"Invalid sdist filename {name!r}.")
        dist_name, version = stem.rsplit("-", maxsplit=1)
        if not dist_name or not version:
            raise ArtifactError(f"Invalid sdist filename {name!r}.")
        return _normalize_name(dist_name), version
    raise ArtifactError(f"Release artifact {path} is not a wheel or source distribution.")


def _semver_to_pep440(version: str) -> str:
    """Convert SemVer2 X.Y.Z[-rc.N] to its normalized PEP 440 form."""
    match = _SEMVER_RE.fullmatch(version)
    if match is None:
        raise ArtifactError(f"Unsupported release version {version!r} for Python distribution matching.")
    core = f"{match.group(1)}.{match.group(2)}.{match.group(3)}"
    return f"{core}rc{match.group(4)}" if match.group(4) is not None else core


@contextmanager
def _temp_smoke_dir() -> Generator[Path, None, None]:
    """Create a temporary smoke-test directory and tolerate transient Windows DLL locks."""
    directory = Path(tempfile.mkdtemp(prefix="release-smoke-")).resolve()
    try:
        yield directory
    finally:
        for attempt in range(_CLEANUP_RETRIES):
            try:
                shutil.rmtree(directory)
                break
            except OSError:
                if attempt + 1 < _CLEANUP_RETRIES:
                    time.sleep(_CLEANUP_DELAY_SECONDS)


def smoke_test_artifact(artifact: Path, python_request: str) -> None:
    """Install one wheel or sdist into an isolated temp venv outside the checkout and import it."""
    if not python_request.strip():
        raise ArtifactError("Smoke-test Python version must not be empty.")
    resolved = artifact.resolve()
    if not resolved.is_file():
        raise ArtifactError(f"Release artifact {resolved} does not exist.")
    with _temp_smoke_dir() as working_root:
        venv_dir = working_root / "venv"
        python_exe = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        _ = _run("uv", "venv", venv_dir, "--python", python_request, cwd=working_root)
        _ = _run(
            "uv",
            "pip",
            "install",
            "--python",
            python_exe,
            "--reinstall-package",
            PROJECT_NAME,
            resolved,
            cwd=working_root,
        )
        import_code = (
            f"import {PACKAGE_NAME}, {PACKAGE_NAME}._native" if ADD_RUST_EXTENSION else f"import {PACKAGE_NAME}"
        )
        _ = _run(python_exe, "-I", "-c", import_code, cwd=working_root)


def build_sdist(out_dir: Path, *, smoke_python: str | None = None) -> Path:
    """Build and consumer-smoke-test one Python source distribution."""
    if smoke_python is not None and not smoke_python.strip():
        raise ArtifactError("--smoke-python must not be empty.")
    output_dir = _prepare_output_dir(out_dir)
    if ADD_RUST_EXTENSION:
        _ = _run(_tool("maturin"), "sdist", "--out", output_dir)
    else:
        _ = _run("uv", "build", "--sdist", "--out-dir", output_dir)
    sdist = _single_distribution(output_dir, suffix=".tar.gz")
    smoke_test_artifact(sdist, smoke_python or MIN_PYTHON)
    return sdist


def _validate_maturin_wheel_tags(wheel: Path, *, uses_manylinux: bool) -> None:
    """Verify a built Maturin wheel carries expected abi3 and manylinux tags."""
    _, _ = _parse_distribution_filename(wheel)
    abi_tag, platform_tag = wheel.name.removesuffix(".whl").split("-")[-2:]
    if RUST_PYTHON_ABI == "abi3" and abi_tag != "abi3":
        raise ArtifactError(f"Built abi3 wheel {wheel.name!r} has unexpected ABI tag {abi_tag!r}.")
    if uses_manylinux and "manylinux" not in platform_tag:
        raise ArtifactError(f"Built Linux wheel {wheel.name!r} is missing a manylinux tag ({platform_tag!r}).")


def _find_python(python_request: str) -> str:
    """Locate one Python interpreter path via uv."""
    python_exe = _run("uv", "python", "find", python_request, capture=True).strip()
    if not python_exe:
        raise ArtifactError(f"Could not locate Python {python_request!r} via uv.")
    return python_exe


def _validate_wheel_options(
    *,
    python_request: str | None,
    target: str | None,
    smoke_pythons: Sequence[str],
) -> None:
    """Validate common wheel-building options up front."""
    if python_request is not None and not python_request.strip():
        raise ArtifactError("--python must not be empty.")
    if any(not item.strip() for item in smoke_pythons):
        raise ArtifactError("--smoke-python values must not be empty.")
    if target is not None:
        if not ADD_RUST_EXTENSION:
            raise ArtifactError("--target is only supported for Rust extension projects.")
        if not target.strip():
            raise ArtifactError("--target must not be empty.")


def _build_pure_python_wheel(
    output_dir: Path,
    *,
    python_request: str | None,
    smoke_pythons: Sequence[str],
) -> tuple[Path, tuple[str, ...]]:
    """Build one pure-Python wheel via uv and return it with its smoke-test Python targets."""
    build_python = python_request or MAX_PYTHON
    python_exe = _find_python(build_python)
    _ = _run("uv", "build", "--wheel", "--out-dir", output_dir, "--python", python_exe)
    wheel = _single_distribution(output_dir, suffix=".whl")
    targets = tuple(smoke_pythons) if smoke_pythons else (build_python,)
    return wheel, targets


def _build_maturin_wheel(
    output_dir: Path,
    *,
    python_request: str | None,
    target: str | None,
    smoke_pythons: Sequence[str],
) -> tuple[Path, tuple[str, ...]]:
    """Build one Maturin wheel, verify abi3/manylinux tags, and return its smoke-test targets."""
    default_python = MIN_PYTHON if RUST_PYTHON_ABI == "abi3" else MAX_PYTHON
    build_python = python_request or default_python
    python_exe = _find_python(build_python)
    uses_manylinux = (target is not None and "unknown-linux-gnu" in target) or (
        target is None and sys.platform == "linux"
    )
    maturin_cmd: list[str | Path] = [_tool("maturin"), "build", "--locked", "--release", "--out", output_dir]
    if target is not None:
        maturin_cmd.extend(("--target", target))
    if uses_manylinux:
        maturin_cmd.extend(("--zig", "--manylinux", _MANYLINUX_POLICY))
    maturin_cmd.extend(("--interpreter", python_exe))
    _ = _run(*maturin_cmd)
    wheel = _single_distribution(output_dir, suffix=".whl")
    _validate_maturin_wheel_tags(wheel, uses_manylinux=uses_manylinux)
    if smoke_pythons:
        targets = tuple(smoke_pythons)
    elif RUST_PYTHON_ABI == "abi3" and MIN_PYTHON != MAX_PYTHON:
        targets = (MIN_PYTHON, MAX_PYTHON)
    else:
        targets = (build_python,)
    return wheel, targets


def build_wheel(
    out_dir: Path,
    *,
    python_request: str | None = None,
    target: str | None = None,
    smoke_pythons: Sequence[str] = (),
) -> Path:
    """Build and consumer-smoke-test one Python wheel."""
    _validate_wheel_options(python_request=python_request, target=target, smoke_pythons=smoke_pythons)
    output_dir = _prepare_output_dir(out_dir)
    if ADD_RUST_EXTENSION:
        wheel, targets = _build_maturin_wheel(
            output_dir, python_request=python_request, target=target, smoke_pythons=smoke_pythons
        )
    else:
        wheel, targets = _build_pure_python_wheel(
            output_dir, python_request=python_request, smoke_pythons=smoke_pythons
        )
    for smoke_python in targets:
        smoke_test_artifact(wheel, smoke_python)
    return wheel


def build_python(
    sdist_out_dir: Path,
    wheel_out_dir: Path,
    *,
    python_request: str | None = None,
    target: str | None = None,
    smoke_pythons: Sequence[str] = (),
) -> tuple[Path, Path]:
    """Validate both output directories up front, then build and smoke-test sdist and wheel."""
    _validate_wheel_options(python_request=python_request, target=target, smoke_pythons=smoke_pythons)
    resolved_sdist = _ensure_empty_output_dir(sdist_out_dir)
    resolved_wheel = _ensure_empty_output_dir(wheel_out_dir)
    if resolved_sdist == resolved_wheel:
        raise ArtifactError("Source distribution and wheel output directories must be distinct.")
    sdist = build_sdist(resolved_sdist)
    wheel = build_wheel(resolved_wheel, python_request=python_request, target=target, smoke_pythons=smoke_pythons)
    return sdist, wheel


def _sha256_file(path: Path) -> str:
    """Compute the lowercase hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(_SHA256_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_expected_cases(expected_cases: Sequence[str]) -> tuple[str, ...]:
    """Validate non-empty, unique, simple directory names for expected wheel cases."""
    if not expected_cases:
        raise ArtifactError("At least one --expected-case is required to assemble a release bundle.")
    for case in expected_cases:
        case_path = Path(case)
        if (
            not case
            or "/" in case
            or "\\" in case
            or case in {".", ".."}
            or case_path.name != case
            or bool(case_path.anchor)
            or bool(case_path.drive)
        ):
            raise ArtifactError(f"Expected wheel case identifier {case!r} must be a simple directory name.")
    if len(set(expected_cases)) != len(expected_cases):
        raise ArtifactError("Expected wheel case identifiers must not contain duplicates.")
    return tuple(expected_cases)


def _collect_bundle_artifacts(
    sdist_dir: Path,
    wheels_dir: Path,
    cases: tuple[str, ...],
    *,
    expected_name: str,
    expected_version: str,
) -> list[Path]:
    """Collect exact expected sdist and wheels and verify unique names, project, and version."""
    resolved_sdist_dir = sdist_dir.resolve()
    if not resolved_sdist_dir.is_dir():
        raise ArtifactError(f"Expected sdist directory {resolved_sdist_dir} does not exist.")
    sdist = _single_distribution(resolved_sdist_dir, suffix=".tar.gz")

    resolved_wheels_dir = wheels_dir.resolve()
    if not resolved_wheels_dir.is_dir():
        raise ArtifactError(f"Expected wheels directory {resolved_wheels_dir} does not exist.")
    actual_entries = sorted(entry for entry in resolved_wheels_dir.iterdir() if entry.name != ".gitignore")
    unexpected = [entry.name for entry in actual_entries if entry.name not in set(cases) or not entry.is_dir()]
    if unexpected:
        raise ArtifactError(f"Unexpected entries in wheels directory {resolved_wheels_dir}: {unexpected!r}.")
    wheels = [_single_distribution(resolved_wheels_dir / case, suffix=".whl") for case in cases]

    collected = sorted([sdist, *wheels], key=lambda item: item.name)
    seen_names: set[str] = set()
    for artifact in collected:
        if artifact.name in seen_names:
            raise ArtifactError(f"Duplicate distribution filename {artifact.name!r} in release bundle.")
        seen_names.add(artifact.name)
        actual_name, actual_version = _parse_distribution_filename(artifact)
        if actual_name != expected_name or actual_version != expected_version:
            raise ArtifactError(
                f"Distribution {artifact.name!r} has ({actual_name!r}, {actual_version!r}), expected ({expected_name!r}, {expected_version!r})."
            )
    return collected


def assemble_bundle(
    sdist_dir: Path,
    wheels_dir: Path,
    out_dir: Path,
    expected_cases: Sequence[str],
    *,
    expected_sha: str | None = None,
) -> Path:
    """Verify release completeness, run twine check, copy distributions, and write SHA256SUMS."""
    cases = _validate_expected_cases(expected_cases)
    if expected_sha is not None:
        normalized_sha = expected_sha.strip()
        if not normalized_sha:
            raise ArtifactError("--expected-sha must not be empty.")
        actual_sha = _run("git", "rev-parse", "HEAD", capture=True).strip()
        if actual_sha != normalized_sha:
            raise ArtifactError(f"Checked-out commit {actual_sha} does not match expected {normalized_sha}.")

    project_version = _run(_tool("cz"), "version", "--project", capture=True).strip()
    collected = _collect_bundle_artifacts(
        sdist_dir,
        wheels_dir,
        cases,
        expected_name=_normalize_name(PROJECT_NAME),
        expected_version=_semver_to_pep440(project_version),
    )
    _ = _run(_tool("twine"), "check", "--strict", *collected)

    bundle_root = out_dir.resolve()
    python_dir = bundle_root / "python"
    checksums = bundle_root / "SHA256SUMS"
    try:
        if python_dir.exists() and (not python_dir.is_dir() or any(python_dir.iterdir())):
            raise ArtifactError(f"Bundle output directory {bundle_root} already contains release bundle files.")
        if checksums.exists():
            raise ArtifactError(f"Bundle output directory {bundle_root} already contains release bundle files.")
        python_dir.mkdir(parents=True, exist_ok=True)
        lines: list[str] = []
        for source in collected:
            destination = python_dir / source.name
            _ = shutil.copy2(source, destination)
            lines.append(f"{_sha256_file(destination)}  python/{destination.name}")
        _ = checksums.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as error:
        raise ArtifactError(f"Could not write release bundle to {bundle_root}: {error}.") from error
    return bundle_root


def _guard_prerelease_upload(resolved: tuple[Path, ...]) -> None:
    """Refuse accidental prerelease uploads to production PyPI."""
    try:
        completed = subprocess.run(
            ("git", "tag", "--points-at", "HEAD"),
            cwd=REPO_ROOT,
            check=False,
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, UnicodeError):
        completed = None
    if completed is not None and completed.returncode == 0:
        for raw_tag in (line.strip() for line in completed.stdout.splitlines() if line.strip()):
            if raw_tag.startswith("v") and _PRERELEASE_RE.search(raw_tag.removeprefix("v")) is not None:
                raise ArtifactError(
                    f"Refusing to publish prerelease tag {raw_tag!r} to PyPI. Pass --allow-prerelease to override."
                )
    for artifact in resolved:
        _, version = _parse_distribution_filename(artifact)
        if _PRERELEASE_RE.search(version) is not None:
            raise ArtifactError(
                f"Refusing to publish prerelease artifact {artifact.name!r} to PyPI. Pass --allow-prerelease to override."
            )


def publish_python(
    artifacts: Sequence[Path],
    *,
    index: str = "pypi",
    publish_url: str | None = None,
    trusted_publishing: str = "automatic",
    allow_prerelease: bool = False,
) -> None:
    """Validate explicit Python distributions and upload them via uv publish."""
    if publish_url is not None and not publish_url.strip():
        raise ArtifactError("--publish-url must not be empty.")
    if publish_url is not None and index == "testpypi":
        raise ArtifactError("Do not combine --index testpypi with an explicit --publish-url.")
    if not artifacts:
        raise ArtifactError("At least one Python release artifact is required for publication.")
    resolved = tuple(sorted({path.resolve() for path in artifacts}))
    invalid = [p for p in resolved if not p.is_file() or not (p.suffix == ".whl" or p.name.endswith(".tar.gz"))]
    if invalid:
        raise ArtifactError(f"Invalid Python release artifacts: {invalid!r}.")

    is_testpypi = publish_url is None and index == "testpypi"
    if not allow_prerelease and not is_testpypi:
        _guard_prerelease_upload(resolved)

    _ = _run(_tool("twine"), "check", "--strict", *resolved)
    upload_args: list[str | Path] = ["uv", "publish", "--trusted-publishing", trusted_publishing]
    target_url = publish_url if publish_url is not None else (_TESTPYPI_URL if is_testpypi else None)
    if target_url is not None:
        upload_args.extend(("--publish-url", target_url))
    upload_args.extend(resolved)
    _ = _run(*upload_args)


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for release artifact operations."""
    parser = argparse.ArgumentParser(prog="release-artifacts.py")
    subparsers = parser.add_subparsers(dest="command", required=True)

    sdist_cmd = subparsers.add_parser("build-sdist", help="Build and smoke-test one source distribution.")
    _ = sdist_cmd.add_argument("--out-dir", type=Path, default=REPO_ROOT / "dist" / "sdist")
    _ = sdist_cmd.add_argument("--smoke-python", default=None)

    wheel_cmd = subparsers.add_parser("build-wheel", help="Build and smoke-test one wheel.")
    _ = wheel_cmd.add_argument("--out-dir", type=Path, default=REPO_ROOT / "dist" / "wheels")
    _ = wheel_cmd.add_argument("--python", dest="python_request", default=None)
    if ADD_RUST_EXTENSION:
        _ = wheel_cmd.add_argument("--target", default=None)
    _ = wheel_cmd.add_argument("--smoke-python", action="append", default=[])

    both_cmd = subparsers.add_parser("build-python", help="Build and smoke-test sdist and local wheel.")
    _ = both_cmd.add_argument("--sdist-out-dir", type=Path, default=REPO_ROOT / "dist" / "sdist")
    _ = both_cmd.add_argument("--wheel-out-dir", type=Path, default=REPO_ROOT / "dist" / "wheels")
    _ = both_cmd.add_argument("--python", dest="python_request", default=None)
    if ADD_RUST_EXTENSION:
        _ = both_cmd.add_argument("--target", default=None)
    _ = both_cmd.add_argument(
        "--smoke-python",
        action="append",
        default=[],
        help="Smoke-test Python version(s) for the built wheel (repeatable; sdist uses MIN_PYTHON).",
    )

    bundle_cmd = subparsers.add_parser("bundle", help="Verify completeness and assemble release-bundle.")
    _ = bundle_cmd.add_argument("--sdist-dir", type=Path, required=True)
    _ = bundle_cmd.add_argument("--wheels-dir", type=Path, required=True)
    _ = bundle_cmd.add_argument("--out-dir", type=Path, required=True)
    _ = bundle_cmd.add_argument("--expected-case", action="append", required=True)
    _ = bundle_cmd.add_argument("--expected-sha", default=None)

    pub_cmd = subparsers.add_parser("publish-python", help="Validate and upload explicit distributions.")
    _ = pub_cmd.add_argument("artifacts", nargs="+", type=Path)
    _ = pub_cmd.add_argument("--index", choices=("pypi", "testpypi"), default="pypi")
    _ = pub_cmd.add_argument("--publish-url", default=None)
    _ = pub_cmd.add_argument("--trusted-publishing", choices=("automatic", "always", "never"), default="automatic")
    _ = pub_cmd.add_argument("--allow-prerelease", action="store_true")

    return parser


def _opt_str(namespace: argparse.Namespace, name: str) -> str | None:
    """Read an optional string attribute from parsed argparse arguments."""
    value: object = getattr(namespace, name, None)
    return value if isinstance(value, str) else None


def _path(namespace: argparse.Namespace, name: str) -> Path:
    """Read a required Path attribute from parsed argparse arguments."""
    value: object = getattr(namespace, name, None)
    if not isinstance(value, Path):
        raise ArtifactError(f"Missing path argument {name!r}.")
    return value


def _str_list(namespace: argparse.Namespace, name: str) -> list[str]:
    """Read a list-of-strings attribute from parsed argparse arguments."""
    value: object = getattr(namespace, name, None)
    if not isinstance(value, list):
        return []
    return [item for item in cast("list[object]", value) if isinstance(item, str)]


def _path_list(namespace: argparse.Namespace, name: str) -> list[Path]:
    """Read a list-of-Paths attribute from parsed argparse arguments."""
    value: object = getattr(namespace, name, None)
    if not isinstance(value, list):
        return []
    return [item for item in cast("list[object]", value) if isinstance(item, Path)]


def _dispatch(args: argparse.Namespace) -> None:
    """Dispatch one parsed artifact subcommand."""
    command = _opt_str(args, "command")
    if command == "build-sdist":
        _ = build_sdist(_path(args, "out_dir"), smoke_python=_opt_str(args, "smoke_python"))
    elif command == "build-wheel":
        _ = build_wheel(
            _path(args, "out_dir"),
            python_request=_opt_str(args, "python_request"),
            target=_opt_str(args, "target"),
            smoke_pythons=_str_list(args, "smoke_python"),
        )
    elif command == "build-python":
        _ = build_python(
            _path(args, "sdist_out_dir"),
            _path(args, "wheel_out_dir"),
            python_request=_opt_str(args, "python_request"),
            target=_opt_str(args, "target"),
            smoke_pythons=_str_list(args, "smoke_python"),
        )
    elif command == "bundle":
        _ = assemble_bundle(
            _path(args, "sdist_dir"),
            _path(args, "wheels_dir"),
            _path(args, "out_dir"),
            _str_list(args, "expected_case"),
            expected_sha=_opt_str(args, "expected_sha"),
        )
    elif command == "publish-python":
        publish_python(
            _path_list(args, "artifacts"),
            index=_opt_str(args, "index") or "pypi",
            publish_url=_opt_str(args, "publish_url"),
            trusted_publishing=_opt_str(args, "trusted_publishing") or "automatic",
            allow_prerelease=bool(getattr(args, "allow_prerelease", False)),
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Run one release artifact command and return a process exit code."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        _dispatch(args)
    except ArtifactError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
