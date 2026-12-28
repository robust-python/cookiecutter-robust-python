"""Noxfile for the {{cookiecutter.project_name}} project."""

import argparse
import os
import re
import shlex
import shutil
{%- if (not cookiecutter.add_rust_extension) or cookiecutter.publish_rust_package %}
import sys
{%- endif %}
import tempfile
from pathlib import Path
from textwrap import dedent
from typing import TypeVar

import nox
from nox.command import CommandFailed
from nox.sessions import Session


nox.options.default_venv_backend = "uv"
nox.options.sessions = [
    "lint-python",
    "typecheck-python",
    "test-python",
    "coverage",
{%- if cookiecutter.add_rust_extension %}
    "lint-rust",
    "typecheck-rust",
    "test-rust",
{%- endif %}
]
{%- if cookiecutter.add_rust_extension %}
os.environ.setdefault("PYO3_USE_ABI3_FORWARD_COMPATIBILITY", "1")
{%- endif %}

PYTHON_VERSIONS: list[str] = {{cookiecutter.python_versions | replace("'", '"')}}
DEFAULT_PYTHON_VERSION: str = PYTHON_VERSIONS[-1]

REPO_ROOT: Path = Path(__file__).parent.resolve()
SRC_FOLDER: Path = REPO_ROOT / "src"
TESTS_FOLDER: Path = REPO_ROOT / "tests"
SCRIPTS_FOLDER: Path = REPO_ROOT / "scripts"
DOCS_FOLDER: Path = REPO_ROOT / "docs"
DOCS_BUILD_DIR: Path = DOCS_FOLDER / "_build" / "html"
BANDIT_CONFIG: Path = REPO_ROOT / "bandit.yml"
COVERAGE_DATA_DIR: Path = TESTS_FOLDER / "results" / "python"
COVERAGE_XML_FILE: Path = REPO_ROOT / "coverage.xml"
COVERAGE_HTML_DIR: Path = REPO_ROOT / "coverage-html"
{%- if cookiecutter.add_rust_extension %}
RUST_MANIFEST: Path = REPO_ROOT / "rust" / "Cargo.toml"
RUST_LOCKFILE: Path = REPO_ROOT / "rust" / "Cargo.lock"
RUST_CORE_MANIFEST: Path = REPO_ROOT / "rust" / "core" / "Cargo.toml"
RUST_PYTHON_MANIFEST: Path = REPO_ROOT / "rust" / "python" / "Cargo.toml"
RUST_VERSION: str = "{{cookiecutter.rust_version}}"
{%- endif %}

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

_SEMVER_RE: re.Pattern[str] = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-rc\.(0|[1-9]\d*))?$")
_PRERELEASE_RE: re.Pattern[str] = re.compile(r"(?:a|b|rc|dev|alpha|beta)[._-]?\d+", re.IGNORECASE)
_TESTPYPI_URL: str = "https://test.pypi.org/legacy/"


_NamespaceT = TypeVar("_NamespaceT", bound=argparse.Namespace)


class _PublishArgs(argparse.Namespace):
    """Typed argparse namespace for publish-python session options."""

    artifacts: list[Path] | None = None
    index: str = "pypi"
    publish_url: str | None = None
    trusted_publishing: str = "automatic"
    allow_prerelease: bool = False


class _TagArgs(argparse.Namespace):
    """Typed argparse namespace for release-tag session options."""

    requested_version: str | None = None


def _sync_session(session: Session, *, group: str, install_project: bool) -> None:
    """Sync one locked dependency group into the session's virtual environment."""
    command: list[str] = ["uv", "sync", "--locked", "--active"]
    if install_project:
        command.extend(("--no-default-groups", "--group", group))
    else:
        command.extend(("--no-install-project", "--only-group", group))
    session.run_install(*command, env={"UV_PROJECT_ENVIRONMENT": session.virtualenv.location})


def _nonempty_path(raw: str) -> Path:
    """Convert one nonempty CLI path argument or reject blank strings."""
    if not raw.strip():
        raise argparse.ArgumentTypeError("path must not be empty")
    return Path(raw)


def _parse_optional_path(session: Session, option: str) -> tuple[Path | None, list[str]]:
    """Parse one optional Nox-owned path flag and return remaining tool arguments."""
    parser = argparse.ArgumentParser(add_help=False, exit_on_error=False, allow_abbrev=False)
    _ = parser.add_argument(option, dest="value", type=_nonempty_path, default=None)
    namespace = argparse.Namespace(value=None)
    try:
        _, remaining = parser.parse_known_args(session.posargs, namespace=namespace)
    except argparse.ArgumentError as error:
        session.error(f"Invalid value for {option}: {error}")
    parsed_value: object = getattr(namespace, "value", None)
    return parsed_value if isinstance(parsed_value, Path) else None, remaining


def _run_release_script(session: Session, script: str, command: str) -> None:
    """Sync locked dev tools into the session venv and invoke one release script command."""
    _sync_session(session, group="dev", install_project=False)
    session.log(f"Running release command '{command}' with py{session.python}...")
    session.run("python", SCRIPTS_FOLDER / script, command, *session.posargs)


def _capture(session: Session, *command: str | Path, external: bool = False) -> str:
    """Run one silent command inside a Nox session and return stripped standard output."""
    result: object = session.run(*command, silent=True, external=external)
    return result.strip() if isinstance(result, str) else ""


def _parse_session_args(
    session: Session,
    parser: argparse.ArgumentParser,
    namespace: _NamespaceT,
) -> _NamespaceT:
    """Parse session.posargs cleanly, translating parser errors to session.error."""
    try:
        return parser.parse_args(session.posargs, namespace=namespace)
    except (argparse.ArgumentError, SystemExit) as error:
        session.error(f"Invalid session arguments: {error}")


def _guard_prerelease_pypi(session: Session, artifacts: tuple[Path, ...]) -> None:
    """Block accidental prerelease uploads to production PyPI."""
    try:
        tags_output = _capture(session, "git", "tag", "--points-at", "HEAD", external=True)
    except CommandFailed:
        tags_output = ""
    for raw_tag in (line.strip() for line in tags_output.splitlines() if line.strip()):
        if raw_tag.startswith("v") and _PRERELEASE_RE.search(raw_tag.removeprefix("v")) is not None:
            session.error(
                f"Refusing to publish prerelease tag {raw_tag!r} to PyPI. Pass --allow-prerelease to override."
            )
    for artifact in artifacts:
        name = artifact.name
        version_part = (
            name.removesuffix(".whl").split("-")[1]
            if name.endswith(".whl") and len(name.removesuffix(".whl").split("-")) in {5, 6}
            else name.removesuffix(".tar.gz").rsplit("-", maxsplit=1)[-1]
        )
        if _PRERELEASE_RE.search(version_part) is not None:
            session.error(
                f"Refusing to publish prerelease artifact {name!r} to PyPI. Pass --allow-prerelease to override."
            )
{%- if cookiecutter.add_rust_extension %}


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


def _pyo3_binding_env(session: Session) -> dict[str, str]:
    """Resolve the active session interpreter into a PyO3 cargo-test environment."""
    python_executable = _session_python_value(session, "sys.executable")
    python_base_prefix = _session_python_value(session, "sys.base_prefix")
    return _pyo3_test_environment(
        python_executable,
        python_base_prefix,
        session.env.get("PATH", os.environ.get("PATH", "")),
        is_windows=os.name == "nt",
    )
{%- endif %}


@nox.session(python=False, name="setup-venv", tags=[ENV])
def setup_venv(session: Session) -> None:
    """Set up the project's virtual environment and lockfiles."""
    session.log(f"Setting up project virtual environment with Python {DEFAULT_PYTHON_VERSION}...")
    session.run("python", SCRIPTS_FOLDER / "setup-venv.py", REPO_ROOT, "-p", DEFAULT_PYTHON_VERSION, external=True)


@nox.session(python=False, name="setup-git", tags=[ENV])
def setup_git(session: Session) -> None:
    """Initialize the local Git repository."""
    session.log("Initializing local Git repository...")
    session.run("python", SCRIPTS_FOLDER / "setup-git.py", REPO_ROOT, external=True)


@nox.session(python=False, name="setup-remote", tags=[ENV])
def setup_remote(session: Session) -> None:
    """Configure the Git remote for the selected repository provider."""
    session.log(f"Configuring Git remote for {REPOSITORY_HOST}/{REPOSITORY_PATH}...")
    session.run(
        "python",
        SCRIPTS_FOLDER / "setup-remote.py",
        REPO_ROOT,
        "--host",
        REPOSITORY_HOST,
        "--path",
        REPOSITORY_PATH,
        external=True,
    )


@nox.session(python=False, name="doctor", tags=[ENV])
def doctor(session: Session) -> None:
    """Report local environment, Git status, and ambient tool versions."""
    session.log("Checking local development environment and ambient tools...")
    session.run("uv", "--version", external=True)
    session.run("git", "status", "--short", "--branch", external=True)
{%- if cookiecutter.add_rust_extension %}
    session.run("cargo", "--version", external=True)
    session.run("rustc", "--version", external=True)
{%- endif %}


@nox.session(python=DEFAULT_PYTHON_VERSION, name="pre-commit")
def precommit(session: Session) -> None:
    """Run or install pre-commit hooks."""
    args: list[str] = session.posargs or ["run", "--all-files", "--show-diff-on-failure"]
    _sync_session(session, group="dev", install_project=False)
    session.log(f"Running pre-commit with args: {args}...")
    session.run("pre-commit", *args)
    if args and args[0] == "install":
        activate_virtualenv_in_precommit_hooks(session)


@nox.session(python=False, name="format-python", tags=[FORMAT])
def format_python(session: Session) -> None:
    """Format Python code with Ruff (pass --check in CI)."""
    session.log("Running Ruff formatter...")
    session.run("uvx", "ruff", "format", *session.posargs, external=True)


@nox.session(python=False, name="lint-python", tags=[LINT, QUALITY])
def lint_python(session: Session) -> None:
    """Check Python code with Ruff (pass --fix locally to apply fixes)."""
    session.log("Running Ruff linter...")
    session.run("uvx", "ruff", "check", *session.posargs, external=True)


@nox.session(python=PYTHON_VERSIONS, name="typecheck-python", tags=[TYPE, QUALITY])
def typecheck_python(session: Session) -> None:
    """Run Basedpyright static type checking across configured Python versions."""
    _sync_session(session, group="dev", install_project=True)
    python_executable = shutil.which("python", path=session.bin)
    if python_executable is None:
        session.error("Could not locate session Python executable for Basedpyright.")
    session.log(f"Running Basedpyright type checks with py{session.python}...")
    session.run(
        "basedpyright",
        "--pythonversion",
        str(session.python),
        "--pythonpath",
        python_executable,
        *session.posargs,
    )


@nox.session(python=PYTHON_VERSIONS, name="test-python", tags=[TEST])
def test_python(session: Session) -> None:
    """Run pytest with per-case JUnit and coverage data (enforced in the coverage session).

    Pass `--report-dir <path>` to override the per-case report directory; all other
    arguments after `--` are forwarded directly to pytest.
    """
    _sync_session(session, group="dev", install_project=True)
    report_dir_arg, pytest_args = _parse_optional_path(session, "--report-dir")
    default_case = f"py{str(session.python).replace('.', '')}"
    report_dir = report_dir_arg or COVERAGE_DATA_DIR / default_case
    report_dir.mkdir(parents=True, exist_ok=True)
    coverage_data_file = report_dir / "coverage.data"
    coverage_data_file.unlink(missing_ok=True)

    session.log(f"Running pytest with py{session.python} (reports in {report_dir})...")
    session.run(
        "pytest",
        f"--cov={PACKAGE_NAME}",
        "--cov-fail-under=0",
        "--cov-report=term",
        f"--cov-report=xml:{report_dir / 'coverage.xml'}",
        f"--junitxml={report_dir / 'junit.xml'}",
        *pytest_args,
        env={"COVERAGE_FILE": str(coverage_data_file)},
    )


@nox.session(python=DEFAULT_PYTHON_VERSION, name="coverage", tags=[COVERAGE])
def coverage(session: Session) -> None:
    """Combine per-case coverage data and enforce the .coveragerc threshold.

    Pass `--data-dir <path>` to combine coverage files from a custom directory.
    """
    _sync_session(session, group="dev", install_project=False)
    data_dir_arg, report_args = _parse_optional_path(session, "--data-dir")
    data_dir = data_dir_arg or COVERAGE_DATA_DIR
    data_files = sorted(data_dir.rglob("coverage.data")) if data_dir.is_dir() else []
    if not data_files:
        session.error(f"No coverage.data files found under {data_dir}. Run test-python first.")

    combined_file = REPO_ROOT / ".coverage"
    combined_file.unlink(missing_ok=True)
    coverage_env = {"COVERAGE_FILE": str(combined_file)}
    session.log(f"Combining {len(data_files)} coverage data file(s) from {data_dir}...")
    session.run("coverage", "combine", "--keep", *data_files, env=coverage_env)
    session.run("coverage", "xml", "-o", COVERAGE_XML_FILE, env=coverage_env)
    session.run("coverage", "html", "--directory", COVERAGE_HTML_DIR, env=coverage_env)
    session.run("coverage", "report", *report_args, env=coverage_env)


@nox.session(python=False, name="security-python", tags=[SECURITY])
def security_python(session: Session) -> None:
    """Run Bandit static security analysis on the Python source package."""
    session.log("Running Bandit static security analysis...")
    session.run(
        "uvx",
        "bandit",
        "-r",
        SRC_FOLDER / PACKAGE_NAME,
        "-c",
        BANDIT_CONFIG,
        "-ll",
        *session.posargs,
        external=True,
    )


@nox.session(python=DEFAULT_PYTHON_VERSION, name="audit-python", tags=[SECURITY])
def audit_python(session: Session) -> None:
    """Audit locked Python runtime, dev, automation, and docs dependencies."""
    _sync_session(session, group="dev", install_project=False)
    cache_dir_arg, audit_args = _parse_optional_path(session, "--cache-dir")
    with tempfile.TemporaryDirectory(prefix="audit-python-") as temporary_dir:
        temp_path = Path(temporary_dir)
        requirements = temp_path / "requirements.txt"
        cache_dir = cache_dir_arg or temp_path / "pip-audit-cache"
        session.log("Exporting locked dependency graph for pip-audit...")
        session.run(
            "uv",
            "export",
            "--locked",
            "--all-groups",
            "--no-emit-project",
            "--no-hashes",
            "--format",
            "requirements.txt",
            "--output-file",
            requirements,
            external=True,
        )
        session.log("Auditing locked Python dependencies with pip-audit...")
        session.run(
            "pip-audit",
            "--requirement",
            requirements,
            "--no-deps",
            "--disable-pip",
            "--cache-dir",
            cache_dir,
            *audit_args,
        )


@nox.session(python=DEFAULT_PYTHON_VERSION, name="build-docs", tags=[DOCS, BUILD])
def build_docs(session: Session) -> None:
    """Build Sphinx HTML documentation with warnings treated as errors.

    Pass `--out-dir <path>` to write rendered HTML to a custom destination.
    """
    _sync_session(session, group="docs", install_project=True)
    out_dir_arg, sphinx_args = _parse_optional_path(session, "--out-dir")
    docs_build_dir = out_dir_arg or DOCS_BUILD_DIR
    docs_build_dir.parent.mkdir(parents=True, exist_ok=True)
    session.log(f"Building Sphinx documentation into {docs_build_dir}...")
    session.run("sphinx-build", "-b", "html", DOCS_FOLDER, docs_build_dir, "-E", "-W", *sphinx_args)


@nox.session(python=DEFAULT_PYTHON_VERSION, name="serve-docs", tags=[DOCS])
def serve_docs(session: Session) -> None:
    """Build and live-serve Sphinx documentation locally."""
    _sync_session(session, group="docs", install_project=True)
    session.log(f"Serving Sphinx documentation from {DOCS_BUILD_DIR}...")
    session.run("sphinx-autobuild", "--open-browser", DOCS_FOLDER, DOCS_BUILD_DIR, *session.posargs)


@nox.session(python=False, name="build-container", tags=[BUILD])
def build_container(session: Session) -> None:
    """Build an optional container image using Docker or Podman when Dockerfile is present."""
    if not (REPO_ROOT / "Dockerfile").is_file():
        session.skip("Dockerfile not present.")

    container_cli: str | None = None
    for candidate in ("docker", "podman"):
        if shutil.which(candidate) is None:
            continue
        try:
            session.run(candidate, "info", success_codes=[0], external=True, silent=True)
            container_cli = candidate
            break
        except CommandFailed:
            continue
    if container_cli is None:
        session.skip("Neither Docker nor Podman is available.")

    image_name = PACKAGE_NAME.replace("_", "-").lower()
    session.log(f"Building container image {image_name}:latest with {container_cli}...")
    session.run(
        container_cli,
        "build",
        REPO_ROOT,
        "-t",
        f"{image_name}:latest",
        "--progress=plain",
        *session.posargs,
        external=True,
    )


@nox.session(python=False, name="tox")
def tox(session: Session) -> None:
    """Run an optional project-local tox.ini matrix via uvx."""
    if not (REPO_ROOT / "tox.ini").is_file():
        session.skip("tox.ini not present.")
    session.log("Running Tox matrix via uvx...")
    session.run("uvx", "tox", *session.posargs, external=True)
{%- if cookiecutter.add_rust_extension %}


@nox.session(python=False, name="format-rust", tags=[FORMAT])
def format_rust(session: Session) -> None:
    """Format Rust workspace code with rustfmt (pass --check in CI)."""
    session.log("Running rustfmt across the Rust workspace...")
    session.run("cargo", "fmt", "--all", "--manifest-path", RUST_MANIFEST, *session.posargs, external=True)


@nox.session(python=False, name="lint-rust", tags=[LINT, QUALITY])
def lint_rust(session: Session) -> None:
    """Run Clippy across the locked Rust workspace."""
    session.log("Running Clippy across the Rust workspace...")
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
        *session.posargs,
        external=True,
    )


@nox.session(python=False, name="typecheck-rust", tags=[TYPE, QUALITY])
def typecheck_rust(session: Session) -> None:
    """Run cargo check across the locked Rust workspace."""
    session.log("Running cargo check across the Rust workspace...")
    session.run(
        "cargo",
        "check",
        "--locked",
        "--workspace",
        "--all-targets",
        "--manifest-path",
        RUST_MANIFEST,
        *session.posargs,
        external=True,
    )


@nox.session(python=DEFAULT_PYTHON_VERSION, name="test-rust", tags=[TEST])
def test_rust(session: Session) -> None:
    """Test the Rust core crate and Python binding crate against the session interpreter."""
    session.log("Running Rust core tests...")
    session.run(
        "cargo",
        "test",
        "--locked",
        "--all-features",
        "--manifest-path",
        RUST_CORE_MANIFEST,
        *session.posargs,
        external=True,
    )
    session.log(f"Running PyO3 binding tests against py{session.python}...")
    session.run(
        "cargo",
        "test",
        "--locked",
        "--all-features",
        "--manifest-path",
        RUST_PYTHON_MANIFEST,
        *session.posargs,
        env=_pyo3_binding_env(session),
        external=True,
    )


@nox.session(python=DEFAULT_PYTHON_VERSION, name="test-rust-msrv")
def test_rust_msrv(session: Session) -> None:
    """Test the Rust workspace with the declared minimum supported Rust version."""
    session.log(f"Running Rust workspace tests with MSRV {RUST_VERSION}...")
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
        *session.posargs,
        env=_pyo3_binding_env(session),
        external=True,
    )


@nox.session(python=False, name="audit-rust", tags=[SECURITY])
def audit_rust(session: Session) -> None:
    """Audit rust/Cargo.lock against the RustSec advisory database."""
    if shutil.which("cargo-audit") is None:
        session.log("Installing cargo-audit...")
        session.run("cargo", "install", "cargo-audit", "--locked", external=True)
    session.log("Auditing Rust dependencies with cargo-audit...")
    session.run("cargo", "audit", "--file", RUST_LOCKFILE, *session.posargs, external=True)


@nox.session(python=False, name="build-rust", tags=[BUILD])
def build_rust(session: Session) -> None:
    """Compile the reusable Rust core crate (pass --target <triple> for cross-targets)."""
    session.log("Building reusable Rust core crate...")
    session.run(
        "cargo",
        "build",
        "--locked",
        "--release",
        "--manifest-path",
        RUST_CORE_MANIFEST,
        *session.posargs,
        external=True,
    )


@nox.session(python=False, name="package-rust", tags=[RELEASE])
def package_rust(session: Session) -> None:
    """Package and verify the reusable Rust core crate archive."""
    session.log("Packaging reusable Rust core crate...")
    session.run("cargo", "package", "--locked", "--manifest-path", RUST_CORE_MANIFEST, *session.posargs, external=True)
{%- endif %}


@nox.session(python=DEFAULT_PYTHON_VERSION, name="release-preview", tags=[RELEASE])
def release_preview(session: Session) -> None:
    """Preview the next Commitizen release bump and changelog."""
    _sync_session(session, group="dev", install_project=False)
    session.log("Previewing next Commitizen release bump...")
    session.run("cz", "bump", "--dry-run", "--yes", *session.posargs)


@nox.session(python=DEFAULT_PYTHON_VERSION, name="release-prepare", tags=[RELEASE])
def release_prepare(session: Session) -> None:
    """Prepare a release or hotfix commit from develop or hotfix/*."""
    _run_release_script(session, "release.py", "prepare")


@nox.session(python=DEFAULT_PYTHON_VERSION, name="release-check", tags=[RELEASE])
def release_check(session: Session) -> None:
    """Validate Commitizen version, changelog, locks, and optional checkout SHA or annotated tag."""
    _run_release_script(session, "release.py", "check")


@nox.session(python=DEFAULT_PYTHON_VERSION, name="release-tag", tags=[RELEASE])
def release_tag(session: Session) -> None:
    """Create a local annotated Git tag for the prepared release version on a clean tree."""
    _sync_session(session, group="dev", install_project=False)
    parser = argparse.ArgumentParser(prog="release-tag", exit_on_error=False, allow_abbrev=False)
    _ = parser.add_argument("requested_version", nargs="?", default=None)
    args = _parse_session_args(session, parser, _TagArgs())
    if _capture(session, "git", "status", "--porcelain", "--untracked-files=normal", external=True):
        session.error("Working tree is not clean. Commit or stash changes before tagging a release.")
    project_version = _capture(session, "cz", "version", "--project")
    target = project_version if args.requested_version is None else args.requested_version.strip().removeprefix("v")
    if _SEMVER_RE.fullmatch(target) is None:
        session.error(f"Requested tag version {target!r} must match SemVer2 (X.Y.Z or X.Y.Z-rc.N).")
    if target != project_version:
        session.error(f"Requested tag 'v{target}' does not match Commitizen project version {project_version!r}.")
    tag = f"v{target}"
    if _capture(session, "git", "tag", "--list", tag, external=True):
        session.error(f"Release tag {tag!r} already exists.")
    session.log(f"Creating annotated release tag {tag}...")
    session.run("git", "tag", "--annotate", tag, "--message", f"Release {tag}", external=True)


@nox.session(python=DEFAULT_PYTHON_VERSION, name="release-notes", tags=[RELEASE])
def release_notes(session: Session) -> None:
    """Write Commitizen release notes for a prepared or tagged version."""
    _run_release_script(session, "release.py", "notes")
{%- if cookiecutter.add_rust_extension %}


@nox.session(python=DEFAULT_PYTHON_VERSION, name="build-python", tags=[BUILD])
def build_python(session: Session) -> None:
    """Build and consumer-test the Python source distribution and local wheel."""
    _run_release_script(session, "release-artifacts.py", "build-python")


@nox.session(python=DEFAULT_PYTHON_VERSION, name="build-python-sdist", tags=[RELEASE])
def build_python_sdist(session: Session) -> None:
    """Build and consumer-test the Python source distribution."""
    _run_release_script(session, "release-artifacts.py", "build-sdist")


@nox.session(python=DEFAULT_PYTHON_VERSION, name="build-python-wheel", tags=[RELEASE])
def build_python_wheel(session: Session) -> None:
    """Build and consumer-test one Python wheel."""
    _run_release_script(session, "release-artifacts.py", "build-wheel")
{%- else %}


@nox.session(python=False, name="build-python", tags=[BUILD])
def build_python(session: Session) -> None:
    """Build and consumer-test the Python source distribution and local wheel."""
    session.log("Building and smoke-testing Python sdist and wheel...")
    session.run(
        sys.executable, SCRIPTS_FOLDER / "release-artifacts.py", "build-python", *session.posargs, external=True
    )


@nox.session(python=False, name="build-python-sdist", tags=[RELEASE])
def build_python_sdist(session: Session) -> None:
    """Build and consumer-test the Python source distribution."""
    session.log("Building and smoke-testing Python source distribution...")
    session.run(sys.executable, SCRIPTS_FOLDER / "release-artifacts.py", "build-sdist", *session.posargs, external=True)


@nox.session(python=False, name="build-python-wheel", tags=[RELEASE])
def build_python_wheel(session: Session) -> None:
    """Build and consumer-test one Python wheel."""
    session.log("Building and smoke-testing Python wheel...")
    session.run(sys.executable, SCRIPTS_FOLDER / "release-artifacts.py", "build-wheel", *session.posargs, external=True)
{%- endif %}


@nox.session(python=DEFAULT_PYTHON_VERSION, name="release-bundle", tags=[RELEASE])
def release_bundle(session: Session) -> None:
    """Verify release completeness and assemble release-bundle/python and SHA256SUMS."""
    _run_release_script(session, "release-artifacts.py", "bundle")


@nox.session(python=DEFAULT_PYTHON_VERSION, name="publish-python", tags=[RELEASE])
def publish_python(session: Session) -> None:
    """Validate and upload explicit Python distributions via uv publish."""
    _sync_session(session, group="dev", install_project=False)
    parser = argparse.ArgumentParser(prog="publish-python", exit_on_error=False, allow_abbrev=False)
    _ = parser.add_argument("artifacts", nargs="+", type=Path)
    _ = parser.add_argument("--index", choices=("pypi", "testpypi"), default="pypi")
    _ = parser.add_argument("--publish-url", default=None)
    _ = parser.add_argument("--trusted-publishing", choices=("automatic", "always", "never"), default="automatic")
    _ = parser.add_argument("--allow-prerelease", action="store_true")
    args = _parse_session_args(session, parser, _PublishArgs())

    if args.publish_url is not None and not args.publish_url.strip():
        session.error("--publish-url must not be empty.")
    if args.publish_url is not None and args.index == "testpypi":
        session.error("Do not combine --index testpypi with an explicit --publish-url.")
    resolved = tuple(sorted({path.resolve() for path in (args.artifacts or [])}))
    invalid = [p for p in resolved if not p.is_file() or not (p.suffix == ".whl" or p.name.endswith(".tar.gz"))]
    if invalid:
        session.error(f"Invalid Python release artifacts: {invalid!r}.")

    is_testpypi = args.publish_url is None and args.index == "testpypi"
    if not args.allow_prerelease and not is_testpypi:
        _guard_prerelease_pypi(session, resolved)

    session.run("twine", "check", "--strict", *resolved)
    upload_args: list[str | Path] = ["uv", "publish", "--trusted-publishing", args.trusted_publishing]
    target_url = args.publish_url if args.publish_url is not None else (_TESTPYPI_URL if is_testpypi else None)
    if target_url is not None:
        upload_args.extend(("--publish-url", target_url))
    upload_args.extend(resolved)
    session.run(*upload_args, external=True)
{%- if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}


@nox.session(python=False, name="check-rust-semver", tags=[RELEASE])
def check_rust_semver(session: Session) -> None:
    """Compare the public Rust core API against its latest stable crates.io release."""
    session.log("Checking public Rust core API compatibility...")
    session.run(sys.executable, SCRIPTS_FOLDER / "check-rust-semver.py", *session.posargs, external=True)


@nox.session(python=DEFAULT_PYTHON_VERSION, name="publish-rust", tags=[RELEASE])
def publish_rust(session: Session) -> None:
    """Publish the reusable Rust core crate to crates.io from a stable annotated tag."""
    _sync_session(session, group="dev", install_project=False)
    raw_tags = _capture(session, "git", "tag", "--points-at", "HEAD", external=True)
    tags = [
        t
        for t in (line.strip() for line in raw_tags.splitlines())
        if t.startswith("v") and _SEMVER_RE.fullmatch(t.removeprefix("v")) is not None
    ]
    if len(tags) != 1:
        session.error(f"HEAD must sit on exactly one release tag before publishing to crates.io, found {tags!r}.")
    tag = tags[0]
    if _capture(session, "git", "cat-file", "-t", f"refs/tags/{tag}", external=True) != "tag":
        session.error(f"Release tag {tag!r} must be annotated.")
    if "-rc." in tag:
        session.error(f"Refusing to publish release candidate tag {tag!r} to crates.io.")
    project_version = _capture(session, "cz", "version", "--project")
    if tag != f"v{project_version}":
        session.error(f"Tag {tag!r} does not match Commitizen project version {project_version!r}.")
    session.run("cargo", "publish", "--locked", "--manifest-path", RUST_CORE_MANIFEST, external=True)
{%- endif %}


def activate_virtualenv_in_precommit_hooks(session: Session) -> None:
    """Activate virtualenv in hooks installed by pre-commit.

    This function patches git hooks installed by pre-commit to activate the
    session's virtual environment. This allows pre-commit to locate hooks in
    that environment when invoked from git.

    Args:
        session: The Session object.
    """
    assert session.bin is not None  # nosec

    bindirs = [
        bindir[1:-1] if bindir[0] in "'\"" else bindir for bindir in (repr(session.bin), shlex.quote(session.bin))
    ]

    virtualenv = session.env.get("VIRTUAL_ENV")
    if virtualenv is None:
        return

    headers = {
        "python": f"""\
            import os
            os.environ["VIRTUAL_ENV"] = {virtualenv!r}
            os.environ["PATH"] = os.pathsep.join((
                {session.bin!r},
                os.environ.get("PATH", ""),
            ))
            """,
        "bash": f"""\
            VIRTUAL_ENV={shlex.quote(virtualenv)}
            PATH={shlex.quote(session.bin)}"{os.pathsep}$PATH"
            """,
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

        text: str = hook.read_text(encoding="utf-8")

        if not any((Path("A") == Path("a") and bindir.lower() in text.lower()) or bindir in text for bindir in bindirs):
            continue

        lines: list[str] = text.splitlines()

        for executable, header in headers.items():
            if executable in lines[0].lower():
                lines.insert(1, dedent(header))
                hook.write_text("\n".join(lines), encoding="utf-8")
                break
