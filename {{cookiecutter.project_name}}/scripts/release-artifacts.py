"""Build, consumer-smoke-test, and bundle Python release distributions."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path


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
_SHA256_CHUNK_SIZE: int = 65536


class ArtifactError(Exception):
    """Raised when building, verifying, or bundling a distribution fails."""


class _CliArgs(argparse.Namespace):
    """Typed argparse namespace for release artifact subcommands."""

    command: str = ""
    out_dir: Path = REPO_ROOT / "dist"
    sdist_out_dir: Path = REPO_ROOT / "dist" / "sdist"
    wheel_out_dir: Path = REPO_ROOT / "dist" / "wheels"
    sdist_dir: Path = REPO_ROOT / "dist" / "sdist"
    wheels_dir: Path = REPO_ROOT / "dist" / "wheels"
    python_request: str | None = None
    target: str | None = None
    smoke_python: str | None = None
    smoke_pythons: list[str] | None = None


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
    """Run one subprocess and translate failures cleanly."""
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


def smoke_test_artifact(artifact: Path, python_request: str) -> None:
    """Install one wheel or sdist in an isolated uv environment outside the checkout and import it."""
    if not python_request.strip():
        raise ArtifactError("Smoke-test Python version must not be empty.")
    resolved = artifact.resolve()
    if not resolved.is_file():
        raise ArtifactError(f"Release artifact {resolved} does not exist.")
    import_code = f"import {PACKAGE_NAME}, {PACKAGE_NAME}._native" if ADD_RUST_EXTENSION else f"import {PACKAGE_NAME}"
    _ = _run(
        "uv",
        "run",
        "--isolated",
        "--no-project",
        "--reinstall-package",
        PROJECT_NAME,
        "--python",
        python_request,
        "--with",
        resolved,
        "python",
        "-I",
        "-c",
        import_code,
        cwd=Path(tempfile.gettempdir()),
    )


def build_sdist(out_dir: Path, *, smoke_python: str | None = None) -> Path:
    """Build and consumer-smoke-test one Python source distribution."""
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


def _build_pure_python_wheel(
    output_dir: Path,
    *,
    python_request: str | None,
    smoke_pythons: Sequence[str],
) -> tuple[Path, tuple[str, ...]]:
    """Build one pure-Python wheel via uv and return it with its smoke-test Python targets."""
    build_python = python_request or MAX_PYTHON
    _ = _run("uv", "build", "--wheel", "--out-dir", output_dir, "--python", build_python)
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
    python_exe = _run("uv", "python", "find", build_python, capture=True).strip()
    if not python_exe:
        raise ArtifactError(f"Could not locate Python {build_python!r} via uv.")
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
    if target is not None and not ADD_RUST_EXTENSION:
        raise ArtifactError("--target is only supported for Rust extension projects.")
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
    if target is not None and not ADD_RUST_EXTENSION:
        raise ArtifactError("--target is only supported for Rust extension projects.")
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


def assemble_bundle(sdist_dir: Path, wheels_dir: Path, out_dir: Path) -> Path:
    """Collect built sdist and wheels, run twine check, copy unchanged bytes, and write SHA256SUMS."""
    sdist = _single_distribution(sdist_dir.resolve(), suffix=".tar.gz")
    resolved_wheels_dir = wheels_dir.resolve()
    if not resolved_wheels_dir.is_dir():
        raise ArtifactError(f"Expected wheels directory {resolved_wheels_dir} does not exist.")
    wheels = sorted(path for path in resolved_wheels_dir.rglob("*.whl") if path.is_file())
    if not wheels:
        raise ArtifactError(f"No .whl distributions found under {resolved_wheels_dir}.")

    expected_name = _normalize_name(PROJECT_NAME)
    expected_version = _semver_to_pep440(_run(_tool("cz"), "version", "--project", capture=True).strip())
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

    _ = _run(_tool("twine"), "check", "--strict", *collected)
    bundle_root = out_dir.resolve()
    python_dir = bundle_root / "python"
    checksums = bundle_root / "SHA256SUMS"
    try:
        if (python_dir.exists() and (not python_dir.is_dir() or any(python_dir.iterdir()))) or checksums.exists():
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
    _ = wheel_cmd.add_argument("--smoke-python", dest="smoke_pythons", action="append", default=[])

    both_cmd = subparsers.add_parser("build-python", help="Build and smoke-test sdist and local wheel.")
    _ = both_cmd.add_argument("--sdist-out-dir", type=Path, default=REPO_ROOT / "dist" / "sdist")
    _ = both_cmd.add_argument("--wheel-out-dir", type=Path, default=REPO_ROOT / "dist" / "wheels")
    _ = both_cmd.add_argument("--python", dest="python_request", default=None)
    if ADD_RUST_EXTENSION:
        _ = both_cmd.add_argument("--target", default=None)
    _ = both_cmd.add_argument("--smoke-python", dest="smoke_pythons", action="append", default=[])

    bundle_cmd = subparsers.add_parser("bundle", help="Verify distributions and assemble release-bundle.")
    _ = bundle_cmd.add_argument("--sdist-dir", type=Path, default=REPO_ROOT / "dist" / "sdist")
    _ = bundle_cmd.add_argument("--wheels-dir", type=Path, default=REPO_ROOT / "dist" / "wheels")
    _ = bundle_cmd.add_argument("--out-dir", type=Path, default=REPO_ROOT / "release-bundle")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one release artifact command and return a process exit code."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None, namespace=_CliArgs())
    smoke_pythons = args.smoke_pythons or []
    try:
        if args.command == "build-sdist":
            _ = build_sdist(args.out_dir, smoke_python=args.smoke_python)
        elif args.command == "build-wheel":
            _ = build_wheel(
                args.out_dir, python_request=args.python_request, target=args.target, smoke_pythons=smoke_pythons
            )
        elif args.command == "build-python":
            _ = build_python(
                args.sdist_out_dir,
                args.wheel_out_dir,
                python_request=args.python_request,
                target=args.target,
                smoke_pythons=smoke_pythons,
            )
        elif args.command == "bundle":
            _ = assemble_bundle(args.sdist_dir, args.wheels_dir, args.out_dir)
    except ArtifactError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
