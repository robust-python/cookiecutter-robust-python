"""Noxfile for the {{cookiecutter.project_name}} project."""

import argparse
{% if cookiecutter.add_rust_extension -%}
import json
{% endif -%}
import os
import shlex
import shutil
import tempfile
from pathlib import Path
from textwrap import dedent
from typing import List

import nox
from nox.command import CommandFailed
from nox.sessions import Session


nox.options.default_venv_backend = "uv"
os.environ.setdefault("PYO3_USE_ABI3_FORWARD_COMPATIBILITY", "1")

PYTHON_VERSIONS: List[str] = {{cookiecutter.python_versions | replace("'", '"')}}
DEFAULT_PYTHON_VERSION: str = PYTHON_VERSIONS[-1]

REPO_ROOT: Path = Path(__file__).parent.resolve()
TESTS_FOLDER: Path = REPO_ROOT / "tests"
SCRIPTS_FOLDER: Path = REPO_ROOT / "scripts"
RUST_MANIFEST: Path = REPO_ROOT / "rust" / "Cargo.toml"
RUST_CORE_MANIFEST: Path = REPO_ROOT / "rust" / "core" / "Cargo.toml"
RUST_PYTHON_MANIFEST: Path = REPO_ROOT / "rust" / "python" / "Cargo.toml"
CHANGELOG_PATH: Path = REPO_ROOT / "CHANGELOG.md"
RUST_VERSION: str = "{{cookiecutter.rust_version}}"

PROJECT_NAME: str = "{{cookiecutter.project_name}}"
PACKAGE_NAME: str = "{{cookiecutter.package_name}}"
REPOSITORY_HOST: str = "{{cookiecutter.repository_host}}"
REPOSITORY_PATH: str = "{{cookiecutter.repository_path}}"

ENV: str = "env"
FORMAT: str = "format"
LINT: str = "lint"
TYPE: str = "type"
TEST: str = "test"
COVERAGE: str = "coverage"
SECURITY: str = "security"
DOCS: str = "docs"
BUILD: str = "build"
RELEASE: str = "release"
QUALITY: str = "quality"


{% if cookiecutter.add_rust_extension -%}
def _session_python_value(session: Session, expression: str) -> str:
    """Resolve a nonempty value from the Nox session's Python interpreter."""
    result: object = session.run(
        "python",
        "-c",
        f"import sys; print({expression})",
        silent=True,
    )
    if not isinstance(result, str) or not result.strip():
        raise RuntimeError(f"Python query {expression!r} did not return a nonempty value")
    return result.strip()


def _pyo3_test_environment(
    python_executable: str,
    python_base_prefix: str,
    current_path: str | None,
    *,
    is_windows: bool,
) -> dict[str, str]:
    """Build the environment for binding-crate tests that link to Python."""
    environment: dict[str, str] = {"PYO3_PYTHON": python_executable}
    if is_windows:
        environment["PATH"] = (
            os.pathsep.join((python_base_prefix, current_path)) if current_path else python_base_prefix
        )
    return environment


{% endif -%}
@nox.session(python=False, name="setup-venv", tags=[ENV])
def setup_venv(session: Session) -> None:
    """Set up the virtual environment for the current project."""
    session.run("python", SCRIPTS_FOLDER / "setup-venv.py", REPO_ROOT, "-p", PYTHON_VERSIONS[0], external=True)


@nox.session(python=False, name="setup-git", tags=[ENV])
def setup_git(session: Session) -> None:
    """Set up the git repo for the current project."""
    session.run("python", SCRIPTS_FOLDER / "setup-git.py", REPO_ROOT, external=True)


@nox.session(python=False, name="setup-remote")
def setup_remote(session: Session) -> None:
    """Set up the remote repository for the current project."""
    command: list[str | Path] = [
        "python",
        SCRIPTS_FOLDER / "setup-remote.py",
        REPO_ROOT,
        "--host",
        REPOSITORY_HOST,
        "--path",
        REPOSITORY_PATH,
    ]
    session.run(*command, external=True)


@nox.session(python=DEFAULT_PYTHON_VERSION, name="pre-commit", tags=[QUALITY])
def precommit(session: Session) -> None:
    """Lint using pre-commit."""
    args: list[str] = session.posargs or ["run", "--all-files", "--show-diff-on-failure"]

    session.log("Installing pre-commit dependencies...")
    session.install("-e", ".", "--group", "dev")

    session.run("pre-commit", *args)
    if args and args[0] == "install":
        activate_virtualenv_in_precommit_hooks(session)


@nox.session(python=False, name="format-python", tags=[FORMAT, QUALITY])
def format_python(session: Session) -> None:
    """Run Python code formatter (Ruff format)."""
    session.log(f"Running Ruff formatter check with py{session.python}.")
    session.run("uvx", "ruff", "format", *session.posargs)


{% if cookiecutter.add_rust_extension -%}
@nox.session(python=False, name="format-rust", tags=[FORMAT])
def format_rust(session: Session) -> None:
    """Run Rust code formatter (cargo fmt)."""
    session.log("Ensuring rustfmt component is available...")
    session.run("rustup", "component", "add", "rustfmt", external=True)
    session.log("Formatting Rust code...")
    session.run("cargo", "fmt", "--all", "--manifest-path", RUST_MANIFEST, external=True)


{% endif -%}
@nox.session(python=False, name="lint-python", tags=[LINT, QUALITY])
def lint_python(session: Session) -> None:
    """Run Python code linters (Ruff check, Pydocstyle rules)."""
    session.log(f"Running Ruff check with py{session.python}.")
    session.run("uvx", "ruff", "check", "--fix", "--verbose")


{% if cookiecutter.add_rust_extension -%}
@nox.session(python=False, name="lint-rust", tags=[LINT, QUALITY])
def lint_rust(session: Session) -> None:
    """Run Rust code linters (cargo clippy)."""
    session.log("Ensuring clippy component is available...")
    session.run("rustup", "component", "add", "clippy", external=True)
    session.log("Running clippy lints...")
    session.run(
        "cargo",
        "clippy",
        "--locked",
        "--workspace",
        "--all-targets",
        "--all-features",
        "--manifest-path",
        RUST_MANIFEST,
        "--",
        "-D",
        "warnings",
        external=True,
    )


{% endif -%}
@nox.session(python=PYTHON_VERSIONS, name="typecheck")
def typecheck(session: Session) -> None:
    """Run static type checking (Basedpyright) on Python code."""
    session.log("Installing type checking dependencies...")
    session.install("-e", ".", "--group", "dev")
    python_path: Path = Path(shutil.which("python", path=session.bin))

    session.log(f"Running Basedpyright check with py{session.python}.")
    session.run("basedpyright", "--pythonversion", session.python, "--pythonpath", python_path)


@nox.session(python=False, name="security-python", tags=[SECURITY])
def security_python(session: Session) -> None:
    """Run code security checks (Bandit) on Python code."""
    session.log(f"Running Bandit static security analysis with py{session.python}.")
    session.run("uvx", "bandit", "-r", PACKAGE_NAME, "-c", "bandit.yml", "-ll")

    session.log(f"Running pip-audit dependency security check with py{session.python}.")
    session.run("uvx", "pip-audit")


{% if cookiecutter.add_rust_extension -%}
@nox.session(python=False, name="security-rust", tags=[SECURITY])
def security_rust(session: Session) -> None:
    """Run code security checks (cargo audit)."""
    session.log("Ensuring cargo-audit is available...")
    session.run("cargo", "install", "cargo-audit", "--locked", external=True)
    session.run("cargo", "audit", "--file", RUST_MANIFEST.parent / "Cargo.lock", external=True)


{% endif -%}
@nox.session(python=PYTHON_VERSIONS, name="tests-python", tags=[TEST])
def tests_python(session: Session) -> None:
    """Run the Python test suite (pytest with coverage)."""
    session.log("Installing test dependencies...")
    session.install("-e", ".", "--group", "dev")

    session.log(f"Running test suite with py{session.python}.")
    test_results_dir = TESTS_FOLDER / "results"
    test_results_dir.mkdir(parents=True, exist_ok=True)
    junitxml_file = test_results_dir / f"test-results-py{session.python.replace('.', '')}.xml"

    session.run(
        "pytest",
        "--cov={}".format(PACKAGE_NAME),
        "--cov-append",
        "--cov-report=term",
        "--cov-report=xml",
        f"--junitxml={junitxml_file}",
        "tests/",
    )


{% if cookiecutter.add_rust_extension -%}
@nox.session(python=DEFAULT_PYTHON_VERSION, name="tests-rust", tags=[TEST])
def tests_rust(session: Session) -> None:
    """Test the Rust core and Python binding crates."""
    session.run(
        "cargo",
        "test",
        "--locked",
        "--all-features",
        "--manifest-path",
        RUST_CORE_MANIFEST,
        external=True,
    )

    python_executable: str = _session_python_value(session, "sys.executable")
    python_base_prefix: str = _session_python_value(session, "sys.base_prefix")
    session.run(
        "cargo",
        "test",
        "--locked",
        "--all-features",
        "--manifest-path",
        RUST_PYTHON_MANIFEST,
        env=_pyo3_test_environment(
            python_executable,
            python_base_prefix,
            session.env.get("PATH", os.environ.get("PATH", "")),
            is_windows=os.name == "nt",
        ),
        external=True,
    )


@nox.session(python=DEFAULT_PYTHON_VERSION, name="tests-rust-msrv", tags=[TEST])
def tests_rust_msrv(session: Session) -> None:
    """Test the Rust workspace with its minimum supported Rust version."""
    python_executable: str = _session_python_value(session, "sys.executable")
    python_base_prefix: str = _session_python_value(session, "sys.base_prefix")
    session.run(
        "rustup",
        "run",
        RUST_VERSION,
        "cargo",
        "test",
        "--locked",
        "--all-features",
        "--manifest-path",
        RUST_MANIFEST,
        env=_pyo3_test_environment(
            python_executable,
            python_base_prefix,
            session.env.get("PATH", os.environ.get("PATH", "")),
            is_windows=os.name == "nt",
        ),
        external=True,
    )


{% endif -%}
@nox.session(python=DEFAULT_PYTHON_VERSION, name="build-docs", tags=[DOCS, BUILD])
def docs_build(session: Session) -> None:
    """Build the project documentation (Sphinx)."""
    session.log("Installing documentation dependencies...")
    session.install("-e", ".", "--group", "docs")

    session.log(f"Building documentation with py{session.python}.")
    docs_build_dir = Path("docs") / "_build" / "html"

    session.log(f"Cleaning build directory: {docs_build_dir}")
    session.run("sphinx-build", "-b", "html", "docs", str(docs_build_dir), "-E")

    session.log("Building documentation.")
    session.run("sphinx-build", "-b", "html", "docs", str(docs_build_dir), "-W")


@nox.session(python=DEFAULT_PYTHON_VERSION, name="docs", tags=[DOCS, BUILD])
def docs(session: Session) -> None:
    """Build and serve the project documentation (Sphinx)."""
    session.log("Installing documentation dependencies...")
    session.install("-e", ".", "--group", "docs")

    session.log(f"Building documentation with py{session.python}.")
    docs_build_dir = Path("docs") / "_build" / "html"

    session.log(f"Cleaning build directory: {docs_build_dir}")
    session.run("sphinx-build", "-b", "html", "docs", str(docs_build_dir), "-E")

    session.log("Building and serving documentation.")
    session.run("sphinx-autobuild", "--open-browser", "docs", str(docs_build_dir))


@nox.session(python=False, name="build-python", tags=[BUILD])
def build_python(session: Session) -> None:
    """Build sdist and wheel packages (uv build)."""
    session.log(f"Building sdist and wheel packages with py{session.python}.")
    {% if cookiecutter.add_rust_extension -%}
    session.run("uvx", "maturin", "develop", "--uv", "--locked")
    {% else -%}
    session.run("uv", "build", "--sdist", "--wheel", "--out-dir", "dist/", external=True)
    {% endif -%}

    session.log("Built packages in ./dist directory:")
    for path in Path("dist/").glob("*"):
        session.log(f"- {path.name}")


{% if cookiecutter.add_rust_extension -%}
@nox.session(python=False, name="build-rust", tags=[BUILD])
def build_rust(session: Session) -> None:
    """Build the reusable Rust core for potential independent publishing."""
    session.log("Building the reusable Rust core...")
    session.run("cargo", "build", "--locked", "--release", "--manifest-path", RUST_CORE_MANIFEST, external=True)


{% endif -%}
{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package -%}
def _check_rust_semver(session: Session) -> None:
    """Install the current checker and compare the published Rust API."""
    session.run("cargo", "install", "cargo-semver-checks", "--locked", external=True)
    session.run("python", SCRIPTS_FOLDER / "check_rust_semver.py", external=True)


@nox.session(python=False, name="check-rust-semver", tags=[QUALITY, RELEASE])
def check_rust_semver(session: Session) -> None:
    """Check the public Rust API against its latest stable crates.io release."""
    _check_rust_semver(session)


{% endif -%}
@nox.session(python=False, name="build-container", tags=[BUILD])
def build_container(session: Session) -> None:
    """Build the Docker container image.

    Requires Docker or Podman installed and running on the host.
    Ensures core project dependencies are synced in the current environment
    *before* the build context is prepared.
    """
    session.log("Building application container image...")
    try:
        session.run("docker", "info", success_codes=[0], external=True, silent=True)
        container_cli = "docker"
    except CommandFailed:
        try:
            session.run("podman", "info", success_codes=[0], external=True, silent=True)
            container_cli = "podman"
        except CommandFailed:
            session.log("Neither Docker nor Podman command found. Please install a container runtime.")
            session.skip("Container runtime not available.")

    current_dir: Path = Path.cwd()
    session.log(f"Ensuring core dependencies are synced in {current_dir.resolve()} for build context...")
    session.install("-e", ".")

    session.log(f"Building Docker image using {container_cli}.")
    project_image_name = PACKAGE_NAME.replace("_", "-").lower()
    session.run(
        container_cli,
        "build",
        str(current_dir),
        "-t",
        f"{project_image_name}:latest",
        "--progress=plain",
        external=True,
    )

    session.log(f"Container image {project_image_name}:latest built locally.")


@nox.session(python=False, name="prepare-release", tags=[RELEASE])
def prepare_release(session: Session) -> None:
    """Have Commitizen update the version and changelog without committing or tagging."""
    if len(session.posargs) != 1:
        session.error("Pass exactly one MAJOR, MINOR, PATCH, or explicit SemVer version.")

    requested_version: str = session.posargs[0]
    bump_arguments: list[str] = []
    if requested_version.upper() in {"MAJOR", "MINOR", "PATCH"}:
        bump_arguments.extend(("--increment", requested_version.upper()))
    else:
        bump_arguments.append(requested_version)
    session.run(
        "uv",
        "run",
        "--locked",
        "cz",
        "bump",
        *bump_arguments,
        "--version-files-only",
        "--changelog",
        "--check-consistency",
        "--yes",
        external=True,
    )
{% if cookiecutter.add_rust_extension %}
    session.run("cargo", "check", "--workspace", "--manifest-path", RUST_MANIFEST, external=True)
{% endif %}

@nox.session(python=False, name="validate-release", tags=[RELEASE])
def validate_release(session: Session) -> None:
    """Validate Commitizen metadata and locked dependency state."""
    project_version: str = _commitizen_project_version(session)
    if not CHANGELOG_PATH.is_file():
        session.error("CHANGELOG.md does not exist; run prepare-release first.")
    changelog_heading: str = f"## v{project_version} ("
    changelog_headings: list[str] = [
        line for line in CHANGELOG_PATH.read_text(encoding="utf-8").splitlines() if line.startswith(changelog_heading)
    ]
    if len(changelog_headings) != 1:
        session.error(f"CHANGELOG.md must contain exactly one {changelog_heading!r} heading.")
    session.run("uv", "lock", "--check", external=True)
{% if cookiecutter.add_rust_extension %}
    metadata_text: object = session.run(
        "cargo",
        "metadata",
        "--locked",
        "--no-deps",
        "--format-version",
        "1",
        "--manifest-path",
        RUST_MANIFEST,
        silent=True,
        external=True,
    )
    if not isinstance(metadata_text, str):
        session.error("Cargo did not return workspace metadata.")
    metadata: object = json.loads(metadata_text)
    if not isinstance(metadata, dict) or not isinstance(metadata.get("packages"), list):
        session.error("Cargo returned malformed workspace metadata.")
    cargo_versions: set[str] = {
        package["version"]
        for package in metadata["packages"]
        if isinstance(package, dict) and isinstance(package.get("version"), str)
    }
    if cargo_versions != {project_version}:
        session.error(f"Cargo workspace versions {sorted(cargo_versions)!r} do not match Commitizen {project_version}.")
    session.run("cargo", "package", "--locked", "--manifest-path", RUST_CORE_MANIFEST, external=True)
{% endif %}{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}
    session.run(
        "cargo",
        "publish",
        "--dry-run",
        "--locked",
        "--manifest-path",
        RUST_CORE_MANIFEST,
        external=True,
    )
    _check_rust_semver(session)

{% else %}
{% endif %}
@nox.session(python=False, name="validate-release-tag", tags=[RELEASE])
def validate_release_tag(session: Session) -> None:
    """Require an annotated release tag matching Commitizen's project version."""
    if len(session.posargs) not in {1, 2}:
        session.error("Pass a release tag and optional main branch ref.")
    tag: str = session.posargs[0]
    main_ref: str = session.posargs[1] if len(session.posargs) == 2 else "origin/main"
    expected_tag: str = f"v{_commitizen_project_version(session)}"
    if tag != expected_tag:
        session.error(f"Release tag {tag!r} does not match {expected_tag!r}.")
    tag_type: object = session.run("git", "cat-file", "-t", f"refs/tags/{tag}", silent=True, external=True)
    if not isinstance(tag_type, str) or tag_type.strip() != "tag":
        session.error(f"Release tag {tag!r} must be annotated.")
    session.run(
        "git",
        "merge-base",
        "--is-ancestor",
        f"refs/tags/{tag}^0",
        main_ref,
        external=True,
    )


def _commitizen_project_version(session: Session) -> str:
    """Read the authoritative project version from Commitizen's provider."""
    project_version: object = session.run(
        "uv",
        "run",
        "--locked",
        "cz",
        "version",
        "--project",
        silent=True,
        external=True,
    )
    if not isinstance(project_version, str):
        session.error("Commitizen did not return the project version.")
    version: str = project_version.strip()
    if not version:
        session.error("Commitizen returned an empty project version.")
    return version


@nox.session(python=False, name="build-release", tags=[RELEASE, BUILD])
def build_release(session: Session) -> None:
    """Build and consumer-test one host-compatible release cell."""
    kind, out_dir, target, python_request = _release_build_arguments(session.posargs)
    existing_artifacts: list[Path] = _release_artifacts(out_dir)
    if existing_artifacts:
        session.error(f"Release output directory {out_dir} already contains distribution artifacts.")
    out_dir.mkdir(parents=True, exist_ok=True)
    concrete_python: str | None = None
    if kind in {"wheel", "all"}:
        concrete_python = _resolve_python(session, python_request or DEFAULT_PYTHON_VERSION)
    _build_release_cell(session, kind, out_dir, target, concrete_python)
    artifacts: list[Path] = _release_artifacts(out_dir)
    if not artifacts:
        session.error(f"No release artifacts were built in {out_dir}.")
    session.run("uv", "run", "--locked", "twine", "check", "--strict", *artifacts, external=True)
    for artifact in artifacts:
        _smoke_test_release_artifact(session, artifact, concrete_python or DEFAULT_PYTHON_VERSION)


def _release_artifacts(out_dir: Path) -> list[Path]:
    """List built Python distributions in deterministic order."""
    return sorted((*out_dir.glob("*.whl"), *out_dir.glob("*.tar.gz")))


def _resolve_python(session: Session, request: str) -> str:
    """Resolve one concrete Python executable through uv."""
    executable: object = session.run("uv", "python", "find", request, silent=True, external=True)
    if not isinstance(executable, str) or not executable.strip():
        session.error(f"uv did not resolve Python request {request!r}.")
    return executable.strip()


def _release_build_arguments(arguments: list[str]) -> tuple[str, Path, str | None, str | None]:
    """Parse the portable release-build cell contract."""
    parser = argparse.ArgumentParser(prog="nox -s build-release --")
    parser.add_argument("--kind", choices=("wheel", "sdist", "all"), default="all")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "dist")
    parser.add_argument("--target")
    parser.add_argument("--python")
    options: argparse.Namespace = parser.parse_args(arguments)
    return (
        str(options.kind),
        Path(options.out_dir).resolve(),
        None if options.target is None else str(options.target),
        None if options.python is None else str(options.python),
    )

{% if cookiecutter.add_rust_extension %}
def _build_release_cell(
    session: Session,
    kind: str,
    out_dir: Path,
    target: str | None,
    python_executable: str | None,
) -> None:
    """Build one Maturin release cell."""
    if kind in {"wheel", "all"}:
        supported_targets: set[str] = {
            "x86_64-unknown-linux-gnu",
            "aarch64-unknown-linux-gnu",
            "x86_64-apple-darwin",
            "aarch64-apple-darwin",
            "x86_64-pc-windows-msvc",
        }
        if target is None:
            session.error("Maturin wheel builds require an explicit supported --target.")
        if target not in supported_targets:
            session.error(f"Unsupported Maturin release target {target!r}.")
        wheel_command: list[str | Path] = [
            "uv",
            "run",
            "--locked",
            "maturin",
            "build",
            "--locked",
            "--release",
            "--out",
            out_dir,
        ]
        wheel_command.extend(("--target", target))
        if target in {"x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"}:
            wheel_command.extend(("--zig", "--manylinux", "2014"))
        if python_executable is not None:
            wheel_command.extend(("--interpreter", python_executable))
        session.run(*wheel_command, external=True)
    if kind in {"sdist", "all"}:
        if kind == "sdist" and (target is not None or python_executable is not None):
            session.error("sdist builds do not accept --target or --python.")
        session.run("uv", "run", "--locked", "maturin", "sdist", "--out", out_dir, external=True)
{% else %}
def _build_release_cell(
    session: Session,
    kind: str,
    out_dir: Path,
    target: str | None,
    python_executable: str | None,
) -> None:
    """Build one pure-Python release cell."""
    if target is not None:
        session.error("Pure-Python builds do not accept --target.")
    python_arguments: list[str] = [] if python_executable is None else ["--python", python_executable]
    if kind in {"wheel", "all"}:
        session.run("uv", "build", "--wheel", "--out-dir", out_dir, *python_arguments, external=True)
    if kind in {"sdist", "all"}:
        session.run("uv", "build", "--sdist", "--out-dir", out_dir, external=True)
{% endif %}

def _smoke_test_release_artifact(session: Session, artifact: Path, python_request: str) -> None:
    """Install one wheel or sdist as a consumer and exercise its import."""
    with tempfile.TemporaryDirectory(prefix="release-smoke-") as temporary_directory:
        environment: Path = Path(temporary_directory) / "environment"
        session.run("uv", "venv", environment, "--python", python_request, external=True)
        session.run("uv", "pip", "install", "--python", environment, "--no-deps", artifact, external=True)
        python: Path = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        smoke_code: str = (
            f"import {PACKAGE_NAME} as package; "
            "sample = getattr(package, 'sum_as_string', None); "
            "result = None if sample is None else sample(1, 2); "
            "assert result in (None, '3')"
        )
        session.run(python, "-c", smoke_code, external=True)


@nox.session(python=False, name="smoke-test-release", tags=[RELEASE])
def smoke_test_release(session: Session) -> None:
    """Install and import one host-compatible wheel or source distribution."""
    artifact, python_request = _release_smoke_request(session)
    if not (artifact.suffix == ".whl" or artifact.name.endswith(".tar.gz")):
        session.error(f"Release artifact {artifact} is not a wheel or source distribution.")
    _smoke_test_release_artifact(session, artifact, python_request)


def _release_smoke_request(session: Session) -> tuple[Path, str]:
    """Parse one release artifact and optional Python request from Nox arguments."""
    if len(session.posargs) not in {1, 3}:
        session.error("Pass an artifact and, optionally, --python <request>.")
    artifact: Path = Path(session.posargs[0]).resolve()
    python_request: str = DEFAULT_PYTHON_VERSION
    if len(session.posargs) == 3:
        if session.posargs[1] != "--python":
            session.error("The only optional argument is --python <request>.")
        python_request = session.posargs[2]
    if not artifact.is_file():
        session.error(f"Release artifact {artifact} does not exist.")
    return artifact, python_request


@nox.session(python=False, name="validate-release-sdist", tags=[RELEASE])
def validate_release_sdist(session: Session) -> None:
    """Build, install, and import one source distribution as a consumer."""
    artifact, python_request = _release_smoke_request(session)
    if not artifact.name.endswith(".tar.gz"):
        session.error("Pass one .tar.gz source distribution and optional --python <request>.")
    _smoke_test_release_artifact(session, artifact, python_request)


@nox.session(python=False, name="release-notes", tags=[RELEASE])
def release_notes(session: Session) -> None:
    """Write Commitizen's notes for one version to a forge-ready Markdown file."""
    if len(session.posargs) != 2:
        session.error("Pass a version or tag and an output Markdown path.")
    version: str = session.posargs[0].removeprefix("v")
    project_version: str = _commitizen_project_version(session)
    if version != project_version:
        session.error(f"Requested notes for {version}, but Commitizen reports {project_version}.")
    output_path: Path = Path(session.posargs[1])
    notes: object = session.run(
        "uv",
        "run",
        "--locked",
        "cz",
        "changelog",
        version,
        "--dry-run",
        silent=True,
        external=True,
    )
    if not isinstance(notes, str) or not notes.strip():
        session.error(f"Commitizen produced no release notes for {version}.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(notes.rstrip() + "\n", encoding="utf-8")


@nox.session(python=False, name="publish-python", tags=[RELEASE])
def publish_python(session: Session) -> None:
    """Publish explicitly selected Python artifacts with provider-supplied credentials."""
    parser = argparse.ArgumentParser(prog="nox -s publish-python --")
    parser.add_argument("--repository-url")
    parser.add_argument("--trusted-publishing", choices=("automatic", "always", "never"), default="automatic")
    parser.add_argument("artifacts", nargs="+", type=Path)
    options: argparse.Namespace = parser.parse_args(session.posargs)
    artifacts: list[Path] = sorted({Path(artifact).resolve() for artifact in options.artifacts})
    invalid_artifacts: list[Path] = [
        artifact
        for artifact in artifacts
        if not artifact.is_file() or not (artifact.suffix == ".whl" or artifact.name.endswith(".tar.gz"))
    ]
    if invalid_artifacts:
        session.error(f"Invalid Python release artifacts: {invalid_artifacts!r}.")
    session.run("uv", "run", "--locked", "twine", "check", "--strict", *artifacts, external=True)
    upload_arguments: list[str] = ["--trusted-publishing", str(options.trusted_publishing)]
    if options.repository_url is not None:
        upload_arguments.extend(("--publish-url", str(options.repository_url)))
    session.run("uv", "publish", *upload_arguments, *artifacts, external=True)


{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package -%}
@nox.session(python=False, name="publish-rust", tags=[RELEASE])
def publish_rust(session: Session) -> None:
    """Publish the reusable Rust core with provider-supplied credentials."""
    session.run("cargo", "publish", "--locked", "--manifest-path", RUST_CORE_MANIFEST, *session.posargs, external=True)


{% endif -%}


@nox.session(python=False)
def tox(session: Session) -> None:
    """Run the 'tox' test matrix.

    Requires uvx in PATH. Requires tox.ini file.
    Useful for specific ecosystem conventions (e.g., pytest plugins,
    cookiecutter-driven matrix testing).
    Accepts tox args after '--' (e.g., `nox -s tox -- -e py39`).
    """
    session.log("Running Tox test matrix via uvx...")
    session.install("-e", ".", "--group", "dev")

    tox_ini_path = Path("tox.ini")
    if not tox_ini_path.exists():
        session.log("tox.ini file not found at %s. Tox requires this file.", str(tox_ini_path))
        session.skip("tox.ini not present.")

    session.log("Checking Tox availability via uvx.")
    session.run("tox", "--version", success_codes=[0])

    session.run("tox", *session.posargs)


@nox.session(python=DEFAULT_PYTHON_VERSION, tags=[COVERAGE])
def coverage(session: Session) -> None:
    """Collect and report coverage.

    Requires tests to have been run with --cov and --cov-report=xml across matrix
    (e.g., via `nox -s test-python`).
    """
    session.log("Collecting and reporting coverage across all test runs.")
    session.log(
        "Note: Ensure 'nox -s test-python' was run across all desired Python versions first to generate coverage data."
    )

    session.log("Installing dependencies for coverage report session...")
    session.install("-e", ".", "--group", "dev")

    coverage_combined_file: Path = Path.cwd() / ".coverage"

    session.log("Combining coverage data.")
    try:
        session.run("coverage", "combine")
        session.log(f"Combined coverage data into {coverage_combined_file.resolve()}")
    except CommandFailed as e:
        if e.returncode == 1:
            session.log("No coverage data found to combine. Run tests first with coverage enabled.")
        else:
            session.error(f"Failed to combine coverage data: {e}")
        session.skip("Could not combine coverage data.")

    session.log("Generating HTML coverage report.")
    coverage_html_dir = Path("coverage-html")
    session.run("coverage", "html", "--directory", str(coverage_html_dir))

    session.log("Running terminal coverage report.")
    session.run("coverage", "report")

    session.log(f"Coverage reports generated in ./{coverage_html_dir} and terminal.")


def activate_virtualenv_in_precommit_hooks(session: Session) -> None:
    """Activate virtualenv in hooks installed by pre-commit.

    This function patches git hooks installed by pre-commit to activate the
    session's virtual environment. This allows pre-commit to locate hooks in
    that environment when invoked from git.

    Args:
        session: The Session object.
    """
    assert session.bin is not None  # nosec

    # Only patch hooks containing a reference to this session's bindir. Support
    # quoting rules for Python and bash, but strip the outermost quotes so we
    # can detect paths within the bindir, like <bindir>/python.
    bindirs = [
        bindir[1:-1] if bindir[0] in "'\"" else bindir for bindir in (repr(session.bin), shlex.quote(session.bin))
    ]

    virtualenv = session.env.get("VIRTUAL_ENV")
    if virtualenv is None:
        return

    headers = {
        # pre-commit < 2.16.0
        "python": f"""\
            import os
            os.environ["VIRTUAL_ENV"] = {virtualenv!r}
            os.environ["PATH"] = os.pathsep.join((
                {session.bin!r},
                os.environ.get("PATH", ""),
            ))
            """,
        # pre-commit >= 2.16.0
        "bash": f"""\
            VIRTUAL_ENV={shlex.quote(virtualenv)}
            PATH={shlex.quote(session.bin)}"{os.pathsep}$PATH"
            """,
        # pre-commit >= 2.17.0 on Windows forces sh shebang
        "/bin/sh": f"""\
            VIRTUAL_ENV={shlex.quote(virtualenv)}
            PATH={shlex.quote(session.bin)}"{os.pathsep}$PATH"
            """,
    }

    hookdir: Path = Path(".git") / "hooks"
    if not hookdir.is_dir():
        return

    for hook in hookdir.iterdir():
        if hook.name.endswith(".sample") or not hook.is_file():
            continue

        if not hook.read_bytes().startswith(b"#!"):
            continue

        text: str = hook.read_text()

        if not any((Path("A") == Path("a") and bindir.lower() in text.lower()) or bindir in text for bindir in bindirs):
            continue

        lines: list[str] = text.splitlines()

        for executable, header in headers.items():
            if executable in lines[0].lower():
                lines.insert(1, dedent(header))
                hook.write_text("\n".join(lines))
                break
