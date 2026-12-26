"""Noxfile for the {{cookiecutter.project_name}} project."""

import os
{%- if cookiecutter.add_rust_extension %}
import platform
{%- endif %}
import shlex
import shutil
import tempfile
from pathlib import Path
from textwrap import dedent

import nox
from nox.command import CommandFailed
from nox.sessions import Session


nox.options.default_venv_backend = "uv"
nox.options.sessions = ["lint", "typecheck", "test"]
{%- if cookiecutter.add_rust_extension %}
os.environ.setdefault("PYO3_USE_ABI3_FORWARD_COMPATIBILITY", "1")
{%- endif %}

PYTHON_VERSIONS: list[str] = {{cookiecutter.python_versions | replace("'", '"')}}
MIN_PYTHON_VERSION: str = PYTHON_VERSIONS[0]
DEFAULT_PYTHON_VERSION: str = PYTHON_VERSIONS[-1]

REPO_ROOT: Path = Path(__file__).parent.resolve()
SRC_FOLDER: Path = REPO_ROOT / "src"
TESTS_FOLDER: Path = REPO_ROOT / "tests"
SCRIPTS_FOLDER: Path = REPO_ROOT / "scripts"
{%- if cookiecutter.add_rust_extension %}
RUST_MANIFEST: Path = REPO_ROOT / "rust" / "Cargo.toml"
RUST_LOCKFILE: Path = REPO_ROOT / "rust" / "Cargo.lock"
RUST_CORE_MANIFEST: Path = REPO_ROOT / "rust" / "core" / "Cargo.toml"
RUST_PYTHON_MANIFEST: Path = REPO_ROOT / "rust" / "python" / "Cargo.toml"
RUST_VERSION: str = "{{cookiecutter.rust_version}}"
{%- endif %}

PROJECT_NAME: str = "{{cookiecutter.project_name}}"
PACKAGE_NAME: str = "{{cookiecutter.package_name}}"
REPOSITORY_HOST: str = "{{cookiecutter.repository_host}}"
REPOSITORY_PATH: str = "{{cookiecutter.repository_path}}"


def _sync_session(session: Session, *, group: str, install_project: bool) -> None:
    """Sync one locked dependency group into the session's virtual environment."""
    command: list[str] = ["uv", "sync", "--locked", "--active"]
    if install_project:
        command.extend(("--no-default-groups", "--group", group))
    else:
        command.extend(("--no-install-project", "--only-group", group))
    session.run_install(*command, env={"UV_PROJECT_ENVIRONMENT": session.virtualenv.location})


def _extract_option_value(session: Session, posargs: list[str], option: str) -> tuple[str | None, list[str]]:
    """Pop one optional `--option value` pair from posargs and return the remaining arguments."""
    value: str | None = None
    remaining: list[str] = []
    index = 0
    while index < len(posargs):
        current = posargs[index]
        if current == option:
            if index + 1 >= len(posargs):
                session.error(f"Option {option} requires a value.")
            value = posargs[index + 1]
            index += 2
            continue
        if current.startswith(f"{option}="):
            value = current.split("=", maxsplit=1)[1]
            index += 1
            continue
        remaining.append(current)
        index += 1
    return value, remaining


def _run_release_tool(session: Session, command: str, *extra_args: str) -> None:
    """Delegate one provider-neutral release command to its local CLI."""
    session.run(
        "uv",
        "run",
        "--locked",
        "--only-group",
        "dev",
        "python",
        "-m",
        "scripts.release_tools",
        command,
        *extra_args,
        *session.posargs,
        external=True,
    )
{%- if cookiecutter.add_rust_extension %}


def _host_rust_target(session: Session) -> str:
    """Map the current host OS and architecture to a supported Maturin wheel target."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    targets: dict[tuple[str, str], str] = {
        ("linux", "x86_64"): "x86_64-unknown-linux-gnu",
        ("linux", "amd64"): "x86_64-unknown-linux-gnu",
        ("linux", "aarch64"): "aarch64-unknown-linux-gnu",
        ("linux", "arm64"): "aarch64-unknown-linux-gnu",
        ("darwin", "x86_64"): "x86_64-apple-darwin",
        ("darwin", "arm64"): "aarch64-apple-darwin",
        ("windows", "amd64"): "x86_64-pc-windows-msvc",
        ("windows", "x86_64"): "x86_64-pc-windows-msvc",
    }
    target = targets.get((system, machine))
    if target is None:
        session.error(f"Unsupported host platform {system!r}/{machine!r} for local Maturin wheel builds.")
    return target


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
{%- endif %}


# ---------------------------------------------------------------------------
# Environment setup and diagnostics
# ---------------------------------------------------------------------------


@nox.session(python=False, name="setup-venv")
def setup_venv(session: Session) -> None:
    """Set up the project's virtual environment and lockfiles."""
    session.run("python", SCRIPTS_FOLDER / "setup-venv.py", REPO_ROOT, "-p", DEFAULT_PYTHON_VERSION, external=True)


@nox.session(python=False, name="setup-git")
def setup_git(session: Session) -> None:
    """Set up the local Git repository."""
    session.run("python", SCRIPTS_FOLDER / "setup-git.py", REPO_ROOT, external=True)


@nox.session(python=False, name="setup-remote")
def setup_remote(session: Session) -> None:
    """Configure the Git remote for the selected repository provider."""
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


@nox.session(python=False, name="doctor")
def doctor(session: Session) -> None:
    """Report local environment, Git history, and tool versions."""
    session.run("uv", "--version", external=True)
    session.run("git", "status", "--short", "--branch", external=True)
    session.run(
        "uv",
        "run",
        "--locked",
        "--only-group",
        "dev",
        "cz",
        "version",
        external=True,
    )
{%- if cookiecutter.add_rust_extension %}
    session.run("cargo", "--version", external=True)
    session.run("rustc", "--version", external=True)
{%- endif %}


@nox.session(python=DEFAULT_PYTHON_VERSION, name="pre-commit")
def precommit(session: Session) -> None:
    """Run or install pre-commit hooks."""
    args: list[str] = session.posargs or ["run", "--all-files", "--show-diff-on-failure"]
    _sync_session(session, group="dev", install_project=False)
    session.run("pre-commit", *args)
    if args and args[0] == "install":
        activate_virtualenv_in_precommit_hooks(session)


# ---------------------------------------------------------------------------
# Python quality, testing, security, and documentation
# ---------------------------------------------------------------------------


@nox.session(python=DEFAULT_PYTHON_VERSION, name="format-python")
def format_python(session: Session) -> None:
    """Format Python code with Ruff (pass --check in CI)."""
    _sync_session(session, group="dev", install_project=False)
    session.run("ruff", "format", *session.posargs)


@nox.session(python=DEFAULT_PYTHON_VERSION, name="lint-python")
def lint_python(session: Session) -> None:
    """Report Python lint diagnostics with Ruff (pass --fix locally to apply fixes)."""
    _sync_session(session, group="dev", install_project=False)
    session.run("ruff", "check", *session.posargs)


@nox.session(python=PYTHON_VERSIONS, name="typecheck-python")
def typecheck_python(session: Session) -> None:
    """Run Basedpyright static type checks for one configured Python version."""
    _sync_session(session, group="dev", install_project=True)
    python_executable = shutil.which("python", path=session.bin)
    if python_executable is None:
        session.error("Could not locate session Python executable for Basedpyright.")
    session.run(
        "basedpyright",
        "--pythonversion",
        str(session.python),
        "--pythonpath",
        python_executable,
        *session.posargs,
    )


@nox.session(python=PYTHON_VERSIONS, name="test-python")
def test_python(session: Session) -> None:
    """Run pytest with per-case JUnit and coverage data (enforced in the coverage session)."""
    _sync_session(session, group="dev", install_project=True)
    report_dir_arg, pytest_args = _extract_option_value(session, list(session.posargs), "--report-dir")
    default_case = f"py{str(session.python).replace('.', '')}"
    report_dir = Path(report_dir_arg) if report_dir_arg else TESTS_FOLDER / "results" / "python" / default_case
    report_dir.mkdir(parents=True, exist_ok=True)
    coverage_data_file = report_dir / "coverage.data"
    coverage_data_file.unlink(missing_ok=True)
    has_explicit_target = any(
        not arg.startswith("-") and (REPO_ROOT / arg.split("::", maxsplit=1)[0]).exists() for arg in pytest_args
    )
    target_args = pytest_args if has_explicit_target else ["tests/", *pytest_args]

    session.run(
        "pytest",
        f"--cov={PACKAGE_NAME}",
        "--cov-fail-under=0",
        "--cov-report=term",
        f"--cov-report=xml:{report_dir / 'coverage.xml'}",
        f"--junitxml={report_dir / 'junit.xml'}",
        *target_args,
        env={"COVERAGE_FILE": str(coverage_data_file)},
    )


@nox.session(python=DEFAULT_PYTHON_VERSION, name="coverage")
def coverage(session: Session) -> None:
    """Combine per-case coverage data and enforce the .coveragerc threshold."""
    _sync_session(session, group="dev", install_project=False)
    data_dir_arg, report_args = _extract_option_value(session, list(session.posargs), "--data-dir")
    data_dir = Path(data_dir_arg) if data_dir_arg else TESTS_FOLDER / "results" / "python"
    data_files = sorted(data_dir.rglob("coverage.data")) if data_dir.is_dir() else []
    if not data_files:
        session.error(f"No coverage.data files found under {data_dir}. Run test-python first.")

    combined_file = REPO_ROOT / ".coverage"
    combined_file.unlink(missing_ok=True)
    coverage_env = {"COVERAGE_FILE": str(combined_file)}
    session.run("coverage", "combine", "--keep", *(str(path) for path in data_files), env=coverage_env)
    session.run("coverage", "xml", "-o", "coverage.xml", env=coverage_env)
    session.run("coverage", "html", "--directory", "coverage-html", env=coverage_env)
    session.run("coverage", "report", *report_args, env=coverage_env)


@nox.session(python=DEFAULT_PYTHON_VERSION, name="security-python")
def security_python(session: Session) -> None:
    """Run Bandit static security analysis on the Python source package."""
    _sync_session(session, group="dev", install_project=False)
    session.run("bandit", "-r", str(SRC_FOLDER / PACKAGE_NAME), "-c", "bandit.yml", "-ll", *session.posargs)


@nox.session(python=DEFAULT_PYTHON_VERSION, name="audit-python")
def audit_python(session: Session) -> None:
    """Audit locked Python runtime, dev, automation, and docs dependencies."""
    _sync_session(session, group="dev", install_project=False)
    with tempfile.TemporaryDirectory(prefix="audit-python-") as temporary_dir:
        temp_path = Path(temporary_dir)
        requirements = temp_path / "requirements.txt"
        cache_args: list[str] = []
        if not any(arg == "--cache-dir" or arg.startswith("--cache-dir=") for arg in session.posargs):
            cache_args = ["--cache-dir", str(temp_path / "pip-audit-cache")]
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
            str(requirements),
            external=True,
        )
        session.run(
            "pip-audit",
            "--requirement",
            str(requirements),
            "--no-deps",
            "--disable-pip",
            *cache_args,
            *session.posargs,
        )


@nox.session(python=DEFAULT_PYTHON_VERSION, name="build-docs")
def build_docs(session: Session) -> None:
    """Build Sphinx HTML documentation with warnings treated as errors."""
    _sync_session(session, group="docs", install_project=True)
    out_dir_arg, sphinx_args = _extract_option_value(session, list(session.posargs), "--out-dir")
    docs_build_dir = Path(out_dir_arg) if out_dir_arg else Path("docs") / "_build" / "html"
    docs_build_dir.parent.mkdir(parents=True, exist_ok=True)
    session.run("sphinx-build", "-b", "html", "docs", str(docs_build_dir), "-E", "-W", *sphinx_args)


@nox.session(python=DEFAULT_PYTHON_VERSION, name="serve-docs")
def serve_docs(session: Session) -> None:
    """Build and live-serve Sphinx documentation locally."""
    _sync_session(session, group="docs", install_project=True)
    docs_build_dir = Path("docs") / "_build" / "html"
    session.run("sphinx-autobuild", "--open-browser", "docs", str(docs_build_dir), *session.posargs)


@nox.session(python=False, name="build-container")
def build_container(session: Session) -> None:
    """Build the application container image using Docker or Podman."""
    container_cli: str | None = None
    for candidate in ("docker", "podman"):
        try:
            session.run(candidate, "info", success_codes=[0], external=True, silent=True)
            container_cli = candidate
            break
        except CommandFailed:
            continue
    if container_cli is None:
        session.skip("Neither Docker nor Podman is available.")

    image_name = PACKAGE_NAME.replace("_", "-").lower()
    session.run(
        container_cli,
        "build",
        str(REPO_ROOT),
        "-t",
        f"{image_name}:latest",
        "--progress=plain",
        *session.posargs,
        external=True,
    )


@nox.session(python=False, name="tox")
def tox(session: Session) -> None:
    """Run an optional project-local tox.ini matrix."""
    tox_ini_path = REPO_ROOT / "tox.ini"
    if not tox_ini_path.exists():
        session.skip("tox.ini not present.")
    session.run("uvx", "tox", *session.posargs, external=True)
{%- if cookiecutter.add_rust_extension %}


# ---------------------------------------------------------------------------
# Rust quality, testing, security, and core compilation
# ---------------------------------------------------------------------------


@nox.session(python=False, name="format-rust")
def format_rust(session: Session) -> None:
    """Format Rust workspace code with rustfmt (pass --check in CI)."""
    session.run("cargo", "fmt", "--all", "--manifest-path", RUST_MANIFEST, *session.posargs, external=True)


@nox.session(python=False, name="lint-rust")
def lint_rust(session: Session) -> None:
    """Run Clippy across the locked Rust workspace."""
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


@nox.session(python=False, name="typecheck-rust")
def typecheck_rust(session: Session) -> None:
    """Run cargo check across the locked Rust workspace."""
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


@nox.session(python=DEFAULT_PYTHON_VERSION, name="test-rust")
def test_rust(session: Session) -> None:
    """Test the Rust core crate and Python binding crate against the session interpreter."""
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
    python_executable = _session_python_value(session, "sys.executable")
    python_base_prefix = _session_python_value(session, "sys.base_prefix")
    binding_env = _pyo3_test_environment(
        python_executable,
        python_base_prefix,
        session.env.get("PATH", os.environ.get("PATH", "")),
        is_windows=os.name == "nt",
    )
    session.run(
        "cargo",
        "test",
        "--locked",
        "--all-features",
        "--manifest-path",
        RUST_PYTHON_MANIFEST,
        *session.posargs,
        env=binding_env,
        external=True,
    )


@nox.session(python=DEFAULT_PYTHON_VERSION, name="test-rust-msrv")
def test_rust_msrv(session: Session) -> None:
    """Test the Rust workspace with the declared minimum supported Rust version."""
    python_executable = _session_python_value(session, "sys.executable")
    python_base_prefix = _session_python_value(session, "sys.base_prefix")
    binding_env = _pyo3_test_environment(
        python_executable,
        python_base_prefix,
        session.env.get("PATH", os.environ.get("PATH", "")),
        is_windows=os.name == "nt",
    )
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
        env=binding_env,
        external=True,
    )


@nox.session(python=False, name="audit-rust")
def audit_rust(session: Session) -> None:
    """Audit rust/Cargo.lock against the RustSec advisory database."""
    if shutil.which("cargo-audit") is None:
        session.run("cargo", "install", "cargo-audit", "--locked", external=True)
    session.run("cargo", "audit", "--file", RUST_LOCKFILE, *session.posargs, external=True)


@nox.session(python=False, name="build-rust")
def build_rust(session: Session) -> None:
    """Compile the reusable Rust core crate (pass --target <triple> for cross-targets)."""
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


@nox.session(python=False, name="package-rust")
def package_rust(session: Session) -> None:
    """Package and verify the reusable Rust core crate archive."""
    _run_release_tool(session, "package-rust")
{%- endif %}


# ---------------------------------------------------------------------------
# Release preparation, validation, builds, bundling, and publication
# ---------------------------------------------------------------------------


@nox.session(python=False, name="release-preview")
def release_preview(session: Session) -> None:
    """Preview the next Commitizen release bump and changelog."""
    session.run(
        "uv",
        "run",
        "--locked",
        "--only-group",
        "dev",
        "cz",
        "bump",
        "--dry-run",
        "--yes",
        *session.posargs,
        external=True,
    )


@nox.session(python=False, name="release-prepare")
def release_prepare(session: Session) -> None:
    """Resolve one release version and notify language-specific preparation sessions."""
    output = session.run(
        "uv",
        "run",
        "--locked",
        "--only-group",
        "dev",
        "python",
        "-m",
        "scripts.release_tools",
        "resolve-next-version",
        *session.posargs,
        external=True,
        silent=True,
    )
    if not isinstance(output, str) or not output.strip():
        session.error("Could not resolve the next release version.")
    version = output.strip().splitlines()[-1].strip()
    session.notify("release-prepare-python", posargs=[version])
{%- if cookiecutter.add_rust_extension %}
    session.notify("release-prepare-rust", posargs=[version])
{%- endif %}


@nox.session(python=False, name="release-prepare-python")
def release_prepare_python(session: Session) -> None:
    """Update Python version metadata, uv.lock, and CHANGELOG.md for one version."""
    _run_release_tool(session, "prepare-python")
{%- if cookiecutter.add_rust_extension %}


@nox.session(python=False, name="release-prepare-rust")
def release_prepare_rust(session: Session) -> None:
    """Synchronize rust/Cargo.toml workspace version and refresh rust/Cargo.lock."""
    _run_release_tool(session, "prepare-rust")
{%- endif %}


@nox.session(python=False, name="release-check")
def release_check(session: Session) -> None:
    """Validate Commitizen version, changelog, locks, and optional checkout SHA."""
    _run_release_tool(session, "check")


@nox.session(python=False, name="release-check-tag")
def release_check_tag(session: Session) -> None:
    """Validate an annotated release tag against Commitizen and origin/main."""
    _run_release_tool(session, "check-tag")


@nox.session(python=False, name="release-tag")
def release_tag(session: Session) -> None:
    """Create a local annotated Git tag for the prepared release version."""
    _run_release_tool(session, "tag")


@nox.session(python=False, name="release-notes")
def release_notes(session: Session) -> None:
    """Write Commitizen release notes for a prepared or tagged version."""
    _run_release_tool(session, "notes")


@nox.session(python=False, name="build-python-sdist")
def build_python_sdist(session: Session) -> None:
    """Build and consumer-test the Python source distribution."""
    _run_release_tool(session, "build-sdist")


@nox.session(python=False, name="build-python-wheel")
def build_python_wheel(session: Session) -> None:
    """Build and consumer-test one Python wheel."""
    _run_release_tool(session, "build-wheel")


@nox.session(python=False, name="build-python")
def build_python(session: Session) -> None:
    """Build the Python source distribution and local wheel."""
    session.notify("build-python-sdist")
    wheel_posargs = list(session.posargs)
{%- if cookiecutter.add_rust_extension %}
    has_target = any(arg == "--target" or arg.startswith("--target=") for arg in wheel_posargs)
    if not has_target:
        wheel_posargs = ["--target", _host_rust_target(session), *wheel_posargs]
{%- endif %}
    session.notify("build-python-wheel", posargs=wheel_posargs)


@nox.session(python=False, name="check-python-artifact")
def check_python_artifact(session: Session) -> None:
    """Validate and smoke-test one Python wheel or source distribution."""
    _run_release_tool(session, "check-artifact")


@nox.session(python=False, name="release-bundle")
def release_bundle(session: Session) -> None:
    """Verify release completeness and assemble release-bundle/python and SHA256SUMS."""
    _run_release_tool(session, "bundle")


@nox.session(python=False, name="publish-python")
def publish_python(session: Session) -> None:
    """Validate and upload explicit Python distributions via uv publish."""
    _run_release_tool(session, "publish-python")
{%- if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}


@nox.session(python=False, name="check-rust-semver")
def check_rust_semver(session: Session) -> None:
    """Compare the public Rust core API against its latest stable crates.io release."""
    _run_release_tool(session, "check-rust-semver")


@nox.session(python=False, name="publish-rust")
def publish_rust(session: Session) -> None:
    """Publish the reusable Rust core crate to crates.io from a stable tag."""
    _run_release_tool(session, "publish-rust")
{%- endif %}


@nox.session(python=False, name="release-publish")
def release_publish(session: Session) -> None:
    """Local convenience entry point notifying configured production publication sessions."""
    posargs = list(session.posargs)
    index_value, _ = _extract_option_value(session, posargs, "--index")
    publish_url_value, _ = _extract_option_value(session, posargs, "--publish-url")
    if index_value == "testpypi" or publish_url_value is not None:
        session.error(
            "Use `nox -s publish-python -- --index testpypi ...` for TestPyPI rehearsals; "
            "`release-publish` is reserved for live stable releases."
        )
    session.notify("publish-python", posargs=posargs)
{%- if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}
    session.notify("publish-rust")
{%- endif %}


# ---------------------------------------------------------------------------
# Local convenience aggregates (CI calls the leaf sessions explicitly)
# ---------------------------------------------------------------------------


@nox.session(python=False, name="format")
def format_all(session: Session) -> None:
    """Format code for all configured languages."""
    session.notify("format-python")
{%- if cookiecutter.add_rust_extension %}
    session.notify("format-rust")
{%- endif %}


@nox.session(python=False, name="lint")
def lint_all(session: Session) -> None:
    """Run linters for all configured languages."""
    session.notify("lint-python")
{%- if cookiecutter.add_rust_extension %}
    session.notify("lint-rust")
{%- endif %}


@nox.session(python=False, name="typecheck")
def typecheck_all(session: Session) -> None:
    """Run static type checks for all configured Python versions and languages."""
    for version in PYTHON_VERSIONS:
        session.notify(f"typecheck-python-{version}")
{%- if cookiecutter.add_rust_extension %}
    session.notify("typecheck-rust")
{%- endif %}


@nox.session(python=False, name="test")
def test_all(session: Session) -> None:
    """Run all configured test suites and enforce combined Python coverage."""
    for version in PYTHON_VERSIONS:
        session.notify(f"test-python-{version}")
{%- if cookiecutter.add_rust_extension %}
    session.notify("test-rust")
{%- endif %}
    session.notify("coverage")


@nox.session(python=False, name="audit")
def audit_all(session: Session) -> None:
    """Run dependency vulnerability audits for all configured languages."""
    session.notify("audit-python")
{%- if cookiecutter.add_rust_extension %}
    session.notify("audit-rust")
{%- endif %}


@nox.session(python=False, name="build")
def build_all(session: Session) -> None:
    """Build all configured distribution and core targets."""
    session.notify("build-python")
{%- if cookiecutter.add_rust_extension %}
    session.notify("build-rust")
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
