from __future__ import annotations

import contextlib
import importlib.util
import io
import json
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


def test__validate_contextual_tag_with_matching(
    generated_release_module: ModuleType,
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", "v1.2.3")

    generated_release_module._validate_contextual_tag(
        generated_release_module.ReleaseVersion.from_python("1.2.3"),
    )


def test__validate_contextual_tag_with_mismatch(
    generated_release_module: ModuleType,
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", "v1.2.4")

    with pytest.raises(generated_release_module.VersionMismatchError):
        generated_release_module._validate_contextual_tag(
            generated_release_module.ReleaseVersion.from_python("1.2.3"),
        )
