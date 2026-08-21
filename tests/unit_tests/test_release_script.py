from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import urllib.error
import zipfile
from email.message import Message
from hashlib import sha256
from typing import TYPE_CHECKING

import pytest


if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType
    from typing import Any

    from _pytest.fixtures import FixtureRequest
    from _pytest.monkeypatch import MonkeyPatch


pytestmark = pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)


@pytest.fixture(scope="session")
def generated_release_module(robust_demo: Path) -> ModuleType:
    module_path = robust_demo / "scripts/release.py"
    module_name = f"generated_release_{sha256(str(module_path).encode()).hexdigest()[:12]}"
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {module_path}.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def release_wheel(tmp_path: Path) -> Path:
    path = tmp_path / "robust_python_demo_python-1.2.3-py3-none-any.whl"
    metadata = "Metadata-Version: 2.4\nName: robust-python-demo-python\nVersion: 1.2.3\n"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("robust_python_demo_python-1.2.3.dist-info/METADATA", metadata)
    return path


@pytest.fixture
def release_sdist(tmp_path: Path) -> Path:
    path = tmp_path / "robust-python-demo-python-1.2.3.tar.gz"
    metadata = b"Metadata-Version: 2.4\nName: robust-python-demo-python\nVersion: 1.2.3\n"
    with tarfile.open(path, "w:gz") as archive:
        for name in (
            "robust-python-demo-python-1.2.3/PKG-INFO",
            "robust-python-demo-python-1.2.3/src/robust_python_demo_python.egg-info/PKG-INFO",
        ):
            member = tarfile.TarInfo(name)
            member.size = len(metadata)
            archive.addfile(member, io.BytesIO(metadata))
    return path


def _write_sdist(path: Path, members: dict[str, bytes]) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, contents in members.items():
            member = tarfile.TarInfo(name)
            member.size = len(contents)
            archive.addfile(member, io.BytesIO(contents))


def test__extract_sdist_with_valid_archive(generated_release_module: ModuleType, tmp_path: Path) -> None:
    sdist = tmp_path / "sample-1.0.0.tar.gz"
    _write_sdist(
        sdist,
        {
            "sample-1.0.0/pyproject.toml": b"[build-system]\n",
            "sample-1.0.0/src/sample/__init__.py": b"",
        },
    )

    source_root = generated_release_module._extract_sdist(sdist, tmp_path / "extracted")

    assert (
        source_root.name,
        (source_root / "pyproject.toml").read_bytes(),
        (source_root / "src/sample/__init__.py").is_file(),
    ) == ("sample-1.0.0", b"[build-system]\n", True)


@pytest.mark.parametrize(
    "member_name",
    ["../outside", "sample-1.0.0/../../outside", "/absolute"],
)
def test__extract_sdist_with_unsafe_path(
    generated_release_module: ModuleType,
    tmp_path: Path,
    member_name: str,
) -> None:
    sdist = tmp_path / "unsafe.tar.gz"
    _write_sdist(sdist, {member_name: b"unsafe"})

    with pytest.raises(generated_release_module.ArtifactError):
        generated_release_module._extract_sdist(sdist, tmp_path / "extracted")


def test__extract_sdist_with_multiple_roots(generated_release_module: ModuleType, tmp_path: Path) -> None:
    sdist = tmp_path / "multiple-roots.tar.gz"
    _write_sdist(sdist, {"first/file": b"first", "second/file": b"second"})

    with pytest.raises(generated_release_module.ArtifactError):
        generated_release_module._extract_sdist(sdist, tmp_path / "extracted")


def test__validate_sdist_contents_with_maturin_project(
    generated_release_module: ModuleType,
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "source"
    required = {
        "pyproject.toml": "[tool.maturin]\n",
        "LICENSE": "license\n",
        "src/robust_python_demo_python/__init__.py": "",
        "src/robust_python_demo_python/py.typed": "",
        "src/robust_python_demo_python/_native.pyi": "",
        "rust/Cargo.toml": "[workspace]\n",
        "rust/Cargo.lock": "version = 4\n",
        "rust/core/Cargo.toml": "[package]\n",
        "rust/core/src/lib.rs": "",
        "rust/python/Cargo.toml": "[package]\n",
        "rust/python/src/lib.rs": "",
    }
    for relative, contents in required.items():
        path = source_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")

    generated_release_module._validate_sdist_contents(source_root)


def test__validate_sdist_contents_with_missing_native_stub(
    generated_release_module: ModuleType,
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "source"
    pyproject = source_root / "pyproject.toml"
    pyproject.parent.mkdir(parents=True)
    pyproject.write_text("[tool.maturin]\n", encoding="utf-8")

    with pytest.raises(generated_release_module.ArtifactError):
        generated_release_module._validate_sdist_contents(source_root)


@pytest.fixture
def artifact_manifest(
    request: FixtureRequest,
    generated_release_module: ModuleType,
    release_wheel: Path,
    tmp_path: Path,
) -> Path:
    identity = generated_release_module.identify_artifact(release_wheel)
    payload: dict[str, Any] = {
        "schema_version": 1,
        "distribution": identity.distribution,
        "canonical_distribution": identity.canonical_distribution,
        "version": identity.version,
        "source_commit": "a" * 40,
        "files": [
            {
                "filename": identity.filename,
                "kind": identity.kind,
                "distribution": identity.distribution,
                "canonical_distribution": identity.canonical_distribution,
                "version": identity.version,
                "size": identity.size,
                "sha256": identity.sha256,
                "wheel_tags": {
                    "python": identity.wheel_tags.python,
                    "abi": identity.wheel_tags.abi,
                    "platform": identity.wheel_tags.platform,
                },
            }
        ],
    }
    payload.update(getattr(request, "param", {}))
    path = tmp_path / "release-artifacts.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("python_version", "cargo_version"),
    [
        ("1.2.3", "1.2.3"),
        ("1.2.3a4", "1.2.3-alpha.4"),
        ("1.2.3b4", "1.2.3-beta.4"),
        ("1.2.3rc4", "1.2.3-rc.4"),
    ],
)
def test_release_version_python_cargo_mapping(
    generated_release_module: ModuleType,
    python_version: str,
    cargo_version: str,
) -> None:
    release_version = generated_release_module.ReleaseVersion.from_python(python_version)

    assert (release_version.python, release_version.cargo) == (python_version, cargo_version)


@pytest.mark.parametrize(
    ("cargo_version", "python_version"),
    [
        ("1.2.3", "1.2.3"),
        ("1.2.3-alpha.4", "1.2.3a4"),
        ("1.2.3-beta.4", "1.2.3b4"),
        ("1.2.3-rc.4", "1.2.3rc4"),
    ],
)
def test_release_version_cargo_python_mapping(
    generated_release_module: ModuleType,
    cargo_version: str,
    python_version: str,
) -> None:
    release_version = generated_release_module.ReleaseVersion.from_cargo(cargo_version)

    assert (release_version.cargo, release_version.python) == (cargo_version, python_version)


@pytest.mark.parametrize("version", ["v1.2.3", "1.2", "01.2.3", "1.2.3.post1", "1.2.3.dev1"])
def test_release_version_from_python_with_invalid(generated_release_module: ModuleType, version: str) -> None:
    with pytest.raises(generated_release_module.InvalidVersionError):
        generated_release_module.ReleaseVersion.from_python(version)


@pytest.mark.parametrize(
    ("line_ending", "expected"),
    [
        ("\n", "### Added\n\n- Preserve *this* exactly."),
        ("\r\n", "### Added\r\n\r\n- Preserve *this* exactly."),
    ],
)
def test_extract_release_notes_with_exact_body(
    generated_release_module: ModuleType,
    line_ending: str,
    expected: str,
) -> None:
    changelog = line_ending.join(
        [
            "# Changelog",
            "",
            "## v1.2.3 (2026-08-14)",
            "",
            "### Added",
            "",
            "- Preserve *this* exactly.",
            "",
            "## v1.2.2 (2026-08-01)",
            "",
            "Earlier notes.",
        ]
    )

    actual = generated_release_module.extract_release_notes(
        changelog,
        generated_release_module.ReleaseVersion.from_python("1.2.3"),
    )

    assert actual == expected


def test_extract_release_notes_with_missing(generated_release_module: ModuleType) -> None:
    with pytest.raises(generated_release_module.MissingChangelogSectionError):
        generated_release_module.extract_release_notes(
            "# Changelog\n\n## v1.2.2\n\nEarlier notes.\n",
            generated_release_module.ReleaseVersion.from_python("1.2.3"),
        )


def test_extract_release_notes_with_duplicate(generated_release_module: ModuleType) -> None:
    changelog = "# Changelog\n\n## v1.2.3\n\nOne.\n\n## v1.2.3 (duplicate)\n\nTwo.\n"

    with pytest.raises(generated_release_module.DuplicateChangelogSectionError):
        generated_release_module.extract_release_notes(
            changelog,
            generated_release_module.ReleaseVersion.from_python("1.2.3"),
        )


def test_identify_artifact_with_wheel_identity(
    generated_release_module: ModuleType,
    release_wheel: Path,
) -> None:
    identity = generated_release_module.identify_artifact(release_wheel)

    assert (
        identity.filename,
        identity.kind,
        identity.distribution,
        identity.canonical_distribution,
        identity.version,
        identity.wheel_tags,
    ) == (
        release_wheel.name,
        "wheel",
        "robust-python-demo-python",
        "robust-python-demo-python",
        "1.2.3",
        generated_release_module.WheelTags(python="py3", abi="none", platform="any"),
    )


def test_identify_artifact_with_root_sdist_metadata(
    generated_release_module: ModuleType,
    release_sdist: Path,
) -> None:
    identity = generated_release_module.identify_artifact(release_sdist)

    assert (identity.kind, identity.distribution, identity.version, identity.wheel_tags) == (
        "sdist",
        "robust-python-demo-python",
        "1.2.3",
        None,
    )


@pytest.mark.parametrize("payload", [None, [], "manifest", 1])
def test__load_artifact_manifest_with_non_object(
    generated_release_module: ModuleType,
    tmp_path: Path,
    payload: object,
) -> None:
    path = tmp_path / "release-artifacts.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(generated_release_module.ArtifactError):
        generated_release_module._load_artifact_manifest(path)


@pytest.mark.parametrize(
    "filename",
    ["../release.whl", "subdir/release.whl", "subdir\\release.whl", ".", "C:\\release.whl"],
)
def test__load_artifact_manifest_with_unsafe_filename(
    generated_release_module: ModuleType,
    artifact_manifest: Path,
    filename: str,
) -> None:
    payload = json.loads(artifact_manifest.read_text(encoding="utf-8"))
    payload["files"][0]["filename"] = filename
    artifact_manifest.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(generated_release_module.ArtifactError):
        generated_release_module._load_artifact_manifest(artifact_manifest)


def test_main_extract_notes_with_default_path(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## v1.2.3\n\n### Added\n\n- Exact notes.\n",
        encoding="utf-8",
    )

    status = generated_release_module.main(["extract-notes", "1.2.3"])

    assert (status, (tmp_path / "release-notes.md").read_text(encoding="utf-8")) == (
        0,
        "### Added\n\n- Exact notes.\n",
    )


def test_write_artifact_manifest_with_immutable_identity(
    generated_release_module: ModuleType,
    release_wheel: Path,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    commit = "b" * 40

    def return_commit(*_args: object, **_kwargs: object) -> str:
        return commit

    def return_project_version(_repo: Path) -> object:
        return generated_release_module.ReleaseVersion.from_python("1.2.3")

    monkeypatch.setattr(generated_release_module, "_git", return_commit)
    monkeypatch.setattr(generated_release_module, "read_project_version", return_project_version)
    manifest_path = tmp_path / "manifest" / "release-artifacts.json"

    identities = generated_release_module.write_artifact_manifest(tmp_path, manifest_path, tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert (manifest["source_commit"], manifest["files"][0]["sha256"]) == (commit, identities[0].sha256)


@pytest.mark.parametrize(
    ("remote_overrides", "expected_state"),
    [
        ({}, "identical"),
        ({"size": -1}, "conflict"),
        ({"digests": {"sha256": "0" * 64}}, "conflict"),
    ],
)
def test_compare_registry_artifacts_with_remote_file(
    generated_release_module: ModuleType,
    artifact_manifest: Path,
    monkeypatch: MonkeyPatch,
    remote_overrides: dict[str, Any],
    expected_state: str,
) -> None:
    manifest = json.loads(artifact_manifest.read_text(encoding="utf-8"))
    local_file = manifest["files"][0]
    remote_file = {
        "filename": local_file["filename"],
        "size": local_file["size"],
        "digests": {"sha256": local_file["sha256"]},
    }
    remote_file.update(remote_overrides)
    response = io.BytesIO(json.dumps({"urls": [remote_file]}).encode())

    def return_response(*_args: object, **_kwargs: object) -> contextlib.closing[io.BytesIO]:
        return contextlib.closing(response)

    monkeypatch.setattr(generated_release_module.urllib.request, "urlopen", return_response)

    states = generated_release_module.compare_registry_artifacts("testpypi", artifact_manifest)

    assert states[local_file["filename"]].value == expected_state


def test_compare_registry_artifacts_with_missing_release(
    generated_release_module: ModuleType,
    artifact_manifest: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    def raise_not_found(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.HTTPError("https://test.pypi.org", 404, "Not Found", Message(), None)

    monkeypatch.setattr(generated_release_module.urllib.request, "urlopen", raise_not_found)

    states = generated_release_module.compare_registry_artifacts("testpypi", artifact_manifest)

    assert {state.value for state in states.values()} == {"missing"}


def test_prepare_release_with_failed_bump_preserves_evidence(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    commit = "a" * 40
    calls: list[tuple[str, ...]] = []

    def record_git(*arguments: str, **_kwargs: object) -> str:
        calls.append(arguments)
        if arguments[:3] == ("show-ref", "--verify", "--quiet"):
            raise subprocess.CalledProcessError(1, arguments)
        return ""

    def fail_bump(_request: str, _repo: Path) -> None:
        raise generated_release_module.InvalidVersionError("bump failed")

    monkeypatch.setattr(generated_release_module, "_require_clean_synchronized_develop", lambda _repo: commit)
    monkeypatch.setattr(
        generated_release_module,
        "_next_version",
        lambda _request, _repo: generated_release_module.ReleaseVersion.from_python("1.2.3"),
    )
    monkeypatch.setattr(generated_release_module, "_git", record_git)
    monkeypatch.setattr(generated_release_module, "_bump_with_commitizen", fail_bump)

    with pytest.raises(generated_release_module.ReleasePreparationError):
        generated_release_module.prepare_release("1.2.3", tmp_path)

    flattened = [argument for call in calls for argument in call]
    assert (
        ("checkout", "-b", "release/1.2.3", commit) in calls,
        "--hard" not in flattened,
        "-fd" not in flattened,
        "--all" not in flattened,
        not any(call[:2] == ("branch", "-D") for call in calls),
        not any(call[:1] == ("checkout",) and "-b" not in call for call in calls),
    ) == (True, True, True, True, True, True)


@pytest.mark.parametrize("kind", ["wheel", "sdist", "all"])
def test_main_build_with_kind(
    generated_release_module: ModuleType,
    monkeypatch: MonkeyPatch,
    kind: str,
) -> None:
    received: list[object] = []

    def record_build(*arguments: object) -> list[object]:
        received.extend(arguments)
        return []

    monkeypatch.setattr(generated_release_module, "build_release", record_build)

    status = generated_release_module.main(["build", "--kind", kind])

    assert (status, received[:2]) == (
        0,
        [generated_release_module.Path("dist"), generated_release_module.BuildKind(kind)],
    )


@pytest.mark.parametrize("arguments", [["build"], ["build", "--kind", "binary"]])
def test_main_build_with_invalid_arguments(
    generated_release_module: ModuleType,
    arguments: list[str],
) -> None:
    with pytest.raises(SystemExit) as raised:
        generated_release_module.main(arguments)

    assert raised.value.code == 2


@pytest.mark.parametrize(
    ("event_kind", "fields"),
    [
        ("pull_request", {"branch": "release/1.2.3"}),
        ("workflow_dispatch", {"version_text": "1.2.3"}),
        ("push", {"tag": "v1.2.3"}),
    ],
)
def test_resolve_release_identity_with_explicit_event(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    event_kind: str,
    fields: dict[str, str],
) -> None:
    commit = "b" * 40

    def return_git(*arguments: str, **_kwargs: object) -> str:
        if arguments == ("rev-parse", "HEAD") or arguments[-1].endswith("^{commit}"):
            return commit
        raise AssertionError(arguments)

    monkeypatch.setattr(generated_release_module, "_git", return_git)
    monkeypatch.setattr(
        generated_release_module,
        "read_project_version",
        lambda _repo: generated_release_module.ReleaseVersion.from_python("1.2.3"),
    )

    identity = generated_release_module.resolve_release_identity(
        generated_release_module.ReleaseEventKind(event_kind),
        commit,
        repo=tmp_path,
        **fields,
    )
    output = tmp_path / event_kind / "output"
    generated_release_module.write_release_identity(identity, output)

    assert output.read_text(encoding="utf-8") == (f"version=1.2.3\ncargo_version=1.2.3\ncommit={commit}\ntag=v1.2.3\n")


def test_write_release_identity_with_cargo_prerelease_version(
    generated_release_module: ModuleType,
    tmp_path: Path,
) -> None:
    commit = "b" * 40
    identity = generated_release_module.ReleaseIdentity(
        version=generated_release_module.ReleaseVersion.from_python("1.2.3rc4"),
        tag="v1.2.3rc4",
        commit=commit,
    )
    output = tmp_path / "output"

    generated_release_module.write_release_identity(identity, output)

    assert output.read_text(encoding="utf-8") == (
        f"version=1.2.3rc4\ncargo_version=1.2.3-rc.4\ncommit={commit}\ntag=v1.2.3rc4\n"
    )


@pytest.mark.parametrize(
    ("event_kind", "fields", "expected_error"),
    [
        ("pull_request", {"branch": "feature/not-release"}, "RepositoryStateError"),
        (
            "workflow_dispatch",
            {"version_text": "1.2.3", "branch": "release/1.2.4"},
            "VersionMismatchError",
        ),
        ("push", {"tag": "v1.2.4"}, "TagConflictError"),
    ],
)
def test_resolve_release_identity_with_invalid_relation(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    event_kind: str,
    fields: dict[str, str],
    expected_error: str,
) -> None:
    commit = "c" * 40

    def return_git(*arguments: str, **_kwargs: object) -> str:
        if arguments == ("rev-parse", "HEAD") or arguments == ("rev-parse", f"{commit}^{{commit}}"):
            return commit
        if arguments[0:1] == ("rev-parse",) and arguments[1].startswith("refs/tags/"):
            return "d" * 40
        raise AssertionError(arguments)

    monkeypatch.setattr(generated_release_module, "_git", return_git)

    with pytest.raises(getattr(generated_release_module, expected_error)):
        generated_release_module.resolve_release_identity(
            generated_release_module.ReleaseEventKind(event_kind),
            commit,
            repo=tmp_path,
            **fields,
        )


def test_inspect_crate_version_with_missing(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    archive = tmp_path / "crate.crate"
    archive.write_bytes(b"crate")

    def raise_not_found(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.HTTPError("https://crates.io", 404, "Not Found", Message(), None)

    monkeypatch.setattr(generated_release_module.urllib.request, "urlopen", raise_not_found)

    state = generated_release_module.inspect_crate_version(
        "crate",
        generated_release_module.ReleaseVersion.from_python("1.2.3"),
        archive,
    )

    assert state is generated_release_module.CrateVersionState.MISSING


@pytest.mark.parametrize(
    ("error", "expected_error"),
    [
        (urllib.error.HTTPError("https://crates.io", 503, "Unavailable", Message(), None), "RegistryTransportError"),
        (urllib.error.URLError("timeout"), "RegistryTransportError"),
    ],
)
def test_inspect_crate_version_with_transient_failure(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    error: Exception,
    expected_error: str,
) -> None:
    archive = tmp_path / "crate.crate"
    archive.write_bytes(b"crate")

    def raise_error(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(generated_release_module.urllib.request, "urlopen", raise_error)

    with pytest.raises(getattr(generated_release_module, expected_error)):
        generated_release_module.inspect_crate_version(
            "crate",
            generated_release_module.ReleaseVersion.from_python("1.2.3"),
            archive,
        )


@pytest.mark.parametrize("payload", [{}, {"version": {}}, {"version": {"checksum": "not-a-checksum"}}])
def test_inspect_crate_version_with_invalid_schema(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    payload: dict[str, object],
) -> None:
    archive = tmp_path / "crate.crate"
    archive.write_bytes(b"crate")
    response = io.BytesIO(json.dumps(payload).encode())
    monkeypatch.setattr(
        generated_release_module.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: contextlib.closing(response),
    )

    with pytest.raises(generated_release_module.RegistryResponseError):
        generated_release_module.inspect_crate_version(
            "crate",
            generated_release_module.ReleaseVersion.from_python("1.2.3"),
            archive,
        )


@pytest.mark.parametrize(("matches", "expected"), [(True, "identical"), (False, "conflict")])
def test_inspect_crate_version_with_remote_checksum(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    matches: bool,
    expected: str,
) -> None:
    archive = tmp_path / "crate.crate"
    archive.write_bytes(b"crate")
    checksum = sha256(archive.read_bytes()).hexdigest() if matches else "0" * 64
    response = io.BytesIO(json.dumps({"version": {"checksum": checksum}}).encode())
    monkeypatch.setattr(
        generated_release_module.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: contextlib.closing(response),
    )

    state = generated_release_module.inspect_crate_version(
        "crate",
        generated_release_module.ReleaseVersion.from_python("1.2.3"),
        archive,
    )

    assert state.value == expected


def test_published_crate_has_stable_baseline_with_missing_crate(
    generated_release_module: ModuleType,
    monkeypatch: MonkeyPatch,
) -> None:
    def raise_not_found(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.HTTPError("https://crates.io", 404, "Not Found", Message(), None)

    monkeypatch.setattr(generated_release_module.urllib.request, "urlopen", raise_not_found)

    assert not generated_release_module._published_crate_has_stable_baseline("new-crate")


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.HTTPError("https://crates.io", 503, "Unavailable", Message(), None),
        urllib.error.URLError("timeout"),
    ],
)
def test_published_crate_has_stable_baseline_with_transport_failure(
    generated_release_module: ModuleType,
    monkeypatch: MonkeyPatch,
    error: Exception,
) -> None:
    def raise_error(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(generated_release_module.urllib.request, "urlopen", raise_error)

    with pytest.raises(generated_release_module.RegistryTransportError):
        generated_release_module._published_crate_has_stable_baseline("crate")


@pytest.mark.parametrize(
    ("maximum_stable_version", "expected"),
    [(None, False), ("1.2.3", True)],
)
def test_published_crate_has_stable_baseline(
    generated_release_module: ModuleType,
    monkeypatch: MonkeyPatch,
    maximum_stable_version: str | None,
    expected: bool,
) -> None:
    response = io.BytesIO(json.dumps({"crate": {"max_stable_version": maximum_stable_version}}).encode())
    monkeypatch.setattr(
        generated_release_module.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: contextlib.closing(response),
    )

    assert generated_release_module._published_crate_has_stable_baseline("crate") is expected


@pytest.mark.parametrize(
    "payload",
    [{}, {"crate": {}}, {"crate": {"max_stable_version": ""}}, {"crate": {"max_stable_version": 123}}],
)
def test_published_crate_has_stable_baseline_with_invalid_schema(
    generated_release_module: ModuleType,
    monkeypatch: MonkeyPatch,
    payload: dict[str, object],
) -> None:
    response = io.BytesIO(json.dumps(payload).encode())
    monkeypatch.setattr(
        generated_release_module.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: contextlib.closing(response),
    )

    with pytest.raises(generated_release_module.RegistryResponseError):
        generated_release_module._published_crate_has_stable_baseline("crate")


def test_check_rust_semver_skips_without_stable_baseline(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setattr(generated_release_module, "PUBLISH_RUST_PACKAGE", True)
    monkeypatch.setattr(generated_release_module, "_published_crate_has_stable_baseline", lambda _name: False)
    monkeypatch.setattr(
        generated_release_module,
        "_run_checked",
        lambda *_args, **_kwargs: pytest.fail("first release must not run cargo-semver-checks"),
    )

    assert not generated_release_module.check_rust_semver(tmp_path)


def test_check_rust_semver_checks_published_core(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[str, ...], Path]] = []
    monkeypatch.setattr(generated_release_module, "PUBLISH_RUST_PACKAGE", True)
    monkeypatch.setattr(generated_release_module, "_published_crate_has_stable_baseline", lambda _name: True)
    monkeypatch.setattr(
        generated_release_module,
        "_run_checked",
        lambda command, repo: calls.append((tuple(command), repo)) or "",
    )

    assert generated_release_module.check_rust_semver(tmp_path)
    assert calls == [
        (
            (
                "cargo",
                "semver-checks",
                "check-release",
                "--manifest-path",
                str(generated_release_module.RUST_CORE_MANIFEST_PATH),
            ),
            tmp_path,
        )
    ]


def test_main_crate_state_with_conflict_writes_output_and_fails(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    archive = tmp_path / "crate.crate"
    archive.write_bytes(b"crate")
    output = tmp_path / "github-output"
    monkeypatch.setattr(
        generated_release_module,
        "inspect_crate_version",
        lambda *_args: generated_release_module.CrateVersionState.CONFLICT,
    )

    status = generated_release_module.main(["crate-state", "crate", "1.2.3", str(archive), str(output)])

    assert (status, output.read_text(encoding="utf-8")) == (1, "state=conflict\n")


@pytest.mark.parametrize(
    ("override", "raises_conflict"),
    [
        ({}, False),
        ({"name": "different"}, True),
        ({"body": "different"}, True),
        ({"assets": []}, True),
        ({"draft": True}, True),
    ],
)
def test_ensure_immutable_github_release_with_existing_release(
    generated_release_module: ModuleType,
    artifact_manifest: Path,
    release_wheel: Path,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    override: dict[str, object],
    raises_conflict: bool,
) -> None:
    commit = "a" * 40
    notes = tmp_path / "notes.md"
    notes.write_text("Exact notes.\n", encoding="utf-8")
    manifest = json.loads(artifact_manifest.read_text(encoding="utf-8"))
    local_file = manifest["files"][0]
    manifest["source_commit"] = commit
    artifact_manifest.write_text(json.dumps(manifest), encoding="utf-8")
    payload: dict[str, object] = {
        "tag_name": "v1.2.3",
        "name": "v1.2.3",
        "body": "Exact notes.\n",
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": release_wheel.name,
                "size": local_file["size"],
                "digest": f"sha256:{local_file['sha256']}",
            }
        ],
    }
    payload.update(override)
    checked_calls: list[tuple[str, ...]] = []

    def return_git(*arguments: str, **_kwargs: object) -> str:
        if arguments == ("cat-file", "-t", "refs/tags/v1.2.3"):
            return "tag"
        return commit

    monkeypatch.setattr(generated_release_module, "_git", return_git)
    monkeypatch.setattr(
        generated_release_module,
        "_run_process",
        lambda *_args: subprocess.CompletedProcess([], 0, json.dumps(payload), ""),
    )
    monkeypatch.setattr(
        generated_release_module,
        "_run_checked",
        lambda command, _repo: checked_calls.append(tuple(command)) or "",
    )

    if raises_conflict:
        with pytest.raises(generated_release_module.GitHubReleaseConflictError):
            generated_release_module.ensure_immutable_github_release(
                "v1.2.3", commit, "v1.2.3", notes, artifact_manifest, tmp_path, tmp_path
            )
        result = None
    else:
        result = generated_release_module.ensure_immutable_github_release(
            "v1.2.3", commit, "v1.2.3", notes, artifact_manifest, tmp_path, tmp_path
        )

    assert (result, checked_calls) == (False if not raises_conflict else None, [])


def test_ensure_immutable_github_release_with_missing_creates_without_clobber(
    generated_release_module: ModuleType,
    artifact_manifest: Path,
    release_wheel: Path,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    commit = "a" * 40
    notes = tmp_path / "notes.md"
    notes.write_text("Exact notes.\n", encoding="utf-8")
    manifest = json.loads(artifact_manifest.read_text(encoding="utf-8"))
    manifest["source_commit"] = commit
    artifact_manifest.write_text(json.dumps(manifest), encoding="utf-8")
    checked_calls: list[tuple[str, ...]] = []

    def return_git(*arguments: str, **_kwargs: object) -> str:
        if arguments == ("cat-file", "-t", "refs/tags/v1.2.3"):
            return "tag"
        return commit

    monkeypatch.setattr(generated_release_module, "_git", return_git)
    monkeypatch.setattr(
        generated_release_module,
        "_run_process",
        lambda *_args: subprocess.CompletedProcess([], 1, "", "HTTP 404 Not Found"),
    )
    monkeypatch.setattr(
        generated_release_module,
        "_run_checked",
        lambda command, _repo: checked_calls.append(tuple(command)) or "",
    )

    created = generated_release_module.ensure_immutable_github_release(
        "v1.2.3", commit, "v1.2.3", notes, artifact_manifest, tmp_path, tmp_path
    )

    assert (created, checked_calls[0][:4], "--clobber" not in checked_calls[0], "edit" not in checked_calls[0]) == (
        True,
        ("gh", "release", "create", "v1.2.3"),
        True,
        True,
    )


def test_ensure_immutable_github_release_with_missing_prerelease_sets_flag(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    commit = "a" * 40
    notes = tmp_path / "notes.md"
    notes.write_text("Release candidate.\n", encoding="utf-8")
    checked_calls: list[tuple[str, ...]] = []

    def return_git(*arguments: str, **_kwargs: object) -> str:
        if arguments == ("cat-file", "-t", "refs/tags/v1.2.3rc1"):
            return "tag"
        return commit

    monkeypatch.setattr(generated_release_module, "_git", return_git)
    monkeypatch.setattr(
        generated_release_module,
        "_manifest_release_assets",
        lambda *_args: (generated_release_module.ReleaseVersion.from_python("1.2.3rc1"), {}),
    )
    monkeypatch.setattr(
        generated_release_module,
        "_run_process",
        lambda *_args: subprocess.CompletedProcess([], 1, "", "HTTP 404 Not Found"),
    )
    monkeypatch.setattr(
        generated_release_module,
        "_run_checked",
        lambda command, _repo: checked_calls.append(tuple(command)) or "",
    )

    created = generated_release_module.ensure_immutable_github_release(
        "v1.2.3rc1",
        commit,
        "v1.2.3rc1",
        notes,
        tmp_path / "manifest.json",
        tmp_path,
        tmp_path,
    )

    assert (created, checked_calls[0][-1]) == (True, "--prerelease")


@pytest.mark.parametrize(("remote_prerelease", "raises_conflict"), [(True, False), (False, True)])
def test_ensure_immutable_github_release_with_existing_prerelease(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    remote_prerelease: bool,
    raises_conflict: bool,
) -> None:
    commit = "a" * 40
    notes = tmp_path / "notes.md"
    notes.write_text("Release candidate.\n", encoding="utf-8")
    payload = {
        "tag_name": "v1.2.3rc1",
        "name": "v1.2.3rc1",
        "body": "Release candidate.\n",
        "draft": False,
        "prerelease": remote_prerelease,
        "assets": [],
    }

    def return_git(*arguments: str, **_kwargs: object) -> str:
        if arguments == ("cat-file", "-t", "refs/tags/v1.2.3rc1"):
            return "tag"
        return commit

    monkeypatch.setattr(generated_release_module, "_git", return_git)
    monkeypatch.setattr(
        generated_release_module,
        "_manifest_release_assets",
        lambda *_args: (generated_release_module.ReleaseVersion.from_python("1.2.3rc1"), {}),
    )
    monkeypatch.setattr(
        generated_release_module,
        "_run_process",
        lambda *_args: subprocess.CompletedProcess([], 0, json.dumps(payload), ""),
    )

    if raises_conflict:
        with pytest.raises(generated_release_module.GitHubReleaseConflictError):
            generated_release_module.ensure_immutable_github_release(
                "v1.2.3rc1",
                commit,
                "v1.2.3rc1",
                notes,
                tmp_path / "manifest.json",
                tmp_path,
                tmp_path,
            )
        result = None
    else:
        result = generated_release_module.ensure_immutable_github_release(
            "v1.2.3rc1",
            commit,
            "v1.2.3rc1",
            notes,
            tmp_path / "manifest.json",
            tmp_path,
            tmp_path,
        )

    assert result is (None if raises_conflict else False)


@pytest.mark.parametrize(
    "pull_requests",
    [
        [
            {
                "number": 1,
                "state": "OPEN",
                "headRefOid": "wrong",
                "baseRefName": "develop",
                "headRefName": "backmerge/v1.2.3",
            }
        ],
        [
            {
                "number": 1,
                "state": "OPEN",
                "headRefOid": "merge",
                "baseRefName": "main",
                "headRefName": "backmerge/v1.2.3",
            }
        ],
        [
            {
                "number": 1,
                "state": "CLOSED",
                "headRefOid": "merge",
                "baseRefName": "develop",
                "headRefName": "backmerge/v1.2.3",
            }
        ],
        [
            {
                "number": number,
                "state": "OPEN",
                "headRefOid": "merge",
                "baseRefName": "develop",
                "headRefName": "backmerge/v1.2.3",
            }
            for number in (1, 2)
        ],
    ],
)
def test__verify_existing_backmerge_with_nonmatching_open_pull_request(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    pull_requests: list[dict[str, object]],
) -> None:
    def return_git(*arguments: str, **_kwargs: object) -> str:
        if arguments[:2] == ("rev-parse", "origin/backmerge/v1.2.3^{commit}"):
            return "merge"
        if arguments[:1] == ("rev-list",):
            return "merge develop-parent release"
        if arguments[:1] == ("merge-tree",) or arguments == ("rev-parse", "merge^{tree}"):
            return "tree"
        return ""

    monkeypatch.setattr(generated_release_module, "_git", return_git)
    monkeypatch.setattr(generated_release_module, "_run_checked", lambda *_args: json.dumps(pull_requests))

    with pytest.raises(generated_release_module.BackmergeConflictError):
        generated_release_module._verify_existing_backmerge("backmerge/v1.2.3", "release", tmp_path)


def test__verify_existing_backmerge_with_exact_open_pull_request(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    commands: list[tuple[str, ...]] = []

    def return_git(*arguments: str, **_kwargs: object) -> str:
        commands.append(arguments)
        if arguments[:2] == ("rev-parse", "origin/backmerge/v1.2.3^{commit}"):
            return "merge"
        if arguments[:1] == ("rev-list",):
            return "merge develop-parent release"
        if arguments[:1] == ("merge-tree",) or arguments == ("rev-parse", "merge^{tree}"):
            return "tree"
        return ""

    def return_prs(command: tuple[str, ...], _repo: Path) -> str:
        commands.append(tuple(command))
        return json.dumps(
            [
                {
                    "number": 1,
                    "state": "OPEN",
                    "headRefOid": "merge",
                    "baseRefName": "develop",
                    "headRefName": "backmerge/v1.2.3",
                }
            ]
        )

    monkeypatch.setattr(generated_release_module, "_git", return_git)
    monkeypatch.setattr(generated_release_module, "_run_checked", return_prs)

    exists = generated_release_module._verify_existing_backmerge("backmerge/v1.2.3", "release", tmp_path)

    assert (exists, ("merge-tree", "--write-tree", "develop-parent", "release") in commands, commands[-1]) == (
        True,
        True,
        (
            "gh",
            "pr",
            "list",
            "--state",
            "all",
            "--head",
            "backmerge/v1.2.3",
            "--json",
            "number,state,headRefOid,baseRefName,headRefName",
        ),
    )


def test__verify_existing_backmerge_with_different_merge_tree(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    def return_git(*arguments: str, **_kwargs: object) -> str:
        if arguments[:2] == ("rev-parse", "origin/backmerge/v1.2.3^{commit}"):
            return "merge"
        if arguments[:1] == ("rev-list",):
            return "merge develop-parent release"
        if arguments[:1] == ("merge-tree",):
            return "expected-tree"
        if arguments == ("rev-parse", "merge^{tree}"):
            return "tampered-tree"
        return ""

    monkeypatch.setattr(generated_release_module, "_git", return_git)

    with pytest.raises(generated_release_module.BackmergeConflictError):
        generated_release_module._verify_existing_backmerge("backmerge/v1.2.3", "release", tmp_path)


def test__verify_existing_backmerge_without_pull_request(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    def return_git(*arguments: str, **_kwargs: object) -> str:
        if arguments[:2] == ("rev-parse", "origin/backmerge/v1.2.3^{commit}"):
            return "merge"
        if arguments[:1] == ("rev-list",):
            return "merge develop-parent release"
        if arguments[:1] == ("merge-tree",) or arguments == ("rev-parse", "merge^{tree}"):
            return "tree"
        return ""

    monkeypatch.setattr(generated_release_module, "_git", return_git)
    monkeypatch.setattr(generated_release_module, "_run_checked", lambda *_args: "[]")

    exists = generated_release_module._verify_existing_backmerge("backmerge/v1.2.3", "release", tmp_path)

    assert exists is False


def test_open_release_backmerge_with_exact_remote_branch_without_pull_request(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    commands: list[tuple[str, ...]] = []
    monkeypatch.setattr(generated_release_module, "_require_released_commit", lambda *_args: ("release", "v1.2.3"))
    monkeypatch.setattr(
        generated_release_module,
        "_run_process",
        lambda *_args: subprocess.CompletedProcess([], 0, "remote", ""),
    )
    monkeypatch.setattr(generated_release_module, "_verify_existing_backmerge", lambda *_args: False)
    monkeypatch.setattr(
        generated_release_module,
        "_run_checked",
        lambda command, _repo: commands.append(tuple(command)) or "",
    )

    created = generated_release_module.open_release_backmerge("1.2.3", "release", tmp_path)

    assert (created, commands) == (
        True,
        [
            (
                "gh",
                "pr",
                "create",
                "--base",
                "develop",
                "--head",
                "backmerge/v1.2.3",
                "--title",
                "chore: backmerge v1.2.3 into develop",
                "--body",
                "Backmerge the released main branch into develop after v1.2.3.",
            )
        ],
    )


def test_open_release_backmerge_pushes_without_force(
    generated_release_module: ModuleType,
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    def record_git(*arguments: str, **_kwargs: object) -> str:
        calls.append(arguments)
        if arguments[:3] == ("show-ref", "--verify", "--quiet"):
            raise subprocess.CalledProcessError(1, arguments)
        if arguments == ("status", "--porcelain"):
            return ""
        if arguments[:1] == ("rev-list",):
            return "merge develop-parent release"
        return ""

    monkeypatch.setattr(generated_release_module, "_require_released_commit", lambda *_args: ("release", "v1.2.3"))
    monkeypatch.setattr(
        generated_release_module,
        "_run_process",
        lambda *_args: subprocess.CompletedProcess([], 2, "", ""),
    )
    monkeypatch.setattr(generated_release_module, "_git", record_git)
    monkeypatch.setattr(generated_release_module, "_run_checked", lambda *_args: "")

    created = generated_release_module.open_release_backmerge("1.2.3", "release", tmp_path)

    assert (
        created,
        ("push", "origin", "backmerge/v1.2.3") in calls,
        not any("force" in part for call in calls for part in call),
    ) == (
        True,
        True,
        True,
    )
