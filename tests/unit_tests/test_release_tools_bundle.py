import hashlib
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.plugins.release_tools import RecordingRunner
from tests.plugins.release_tools import RenderedReleaseTools


def _populate_inputs(
    tmp_path: Path,
    *,
    sdist_name: str = "example-1.2.3.tar.gz",
    wheels: dict[str, str] | None = None,
) -> tuple[Path, Path, Path]:
    sdist_dir = tmp_path / "dist" / "sdist"
    wheels_dir = tmp_path / "dist" / "wheels"
    out_dir = tmp_path / "release-bundle"
    sdist_dir.mkdir(parents=True)
    wheels_dir.mkdir(parents=True)
    (sdist_dir / sdist_name).write_bytes(b"sdist-bytes")
    for case_id, wheel_name in (
        wheels or {"linux-x64-abi3": "example-1.2.3-cp310-abi3-manylinux_2_17_x86_64.whl"}
    ).items():
        case_dir = wheels_dir / case_id
        case_dir.mkdir(parents=True)
        (case_dir / wheel_name).write_bytes(f"wheel-{case_id}".encode())
    return sdist_dir, wheels_dir, out_dir


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    ("project_version", "sdist_name", "wheel_name"),
    [
        ("1.2.3", "example-1.2.3.tar.gz", "example-1.2.3-cp310-abi3-manylinux_2_17_x86_64.whl"),
        ("1.2.3-rc.1", "example-1.2.3rc1.tar.gz", "example-1.2.3rc1-cp310-abi3-manylinux_2_17_x86_64.whl"),
    ],
    ids=["stable", "rc"],
)
def test_assemble_bundle_copies_exact_files_and_writes_sha256sums(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
    project_version: str,
    sdist_name: str,
    wheel_name: str,
) -> None:
    sdist_dir, wheels_dir, out_dir = _populate_inputs(
        tmp_path,
        sdist_name=sdist_name,
        wheels={"linux-x64-abi3": wheel_name},
    )
    _ = (sdist_dir / ".gitignore").write_text("*\n", encoding="utf-8")
    _ = (wheels_dir / "linux-x64-abi3" / ".gitignore").write_text("*\n", encoding="utf-8")
    runner = RecordingRunner(["deadbeef", project_version])
    request = release_tools.model.BundleRequest(
        sdist_directory=sdist_dir,
        wheels_directory=wheels_dir,
        output_directory=out_dir,
        expected_cases=("linux-x64-abi3",),
        expected_sha="deadbeef",
    )

    bundle_root = release_tools.bundle.assemble_bundle(runner, release_configuration_factory(tmp_path), request)

    copied_wheel = bundle_root / "python" / wheel_name
    copied_sdist = bundle_root / "python" / sdist_name
    expected_lines = [
        f"{hashlib.sha256(b'wheel-linux-x64-abi3').hexdigest()}  python/{wheel_name}",
        f"{hashlib.sha256(b'sdist-bytes').hexdigest()}  python/{sdist_name}",
    ]
    expected_lines.sort(key=lambda line: line.split("  ", maxsplit=1)[1])
    assert (
        copied_wheel.read_bytes(),
        copied_sdist.read_bytes(),
        (bundle_root / "SHA256SUMS").read_text(encoding="utf-8"),
    ) == (
        b"wheel-linux-x64-abi3",
        b"sdist-bytes",
        "\n".join(expected_lines) + "\n",
    )
    assert any(call[:7] == ("uv", "run", "--locked", "--only-group", "dev", "twine", "check") for call in runner.calls)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_assemble_bundle_rejects_missing_expected_wheel_case(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    sdist_dir, wheels_dir, out_dir = _populate_inputs(tmp_path)
    request = release_tools.model.BundleRequest(
        sdist_directory=sdist_dir,
        wheels_directory=wheels_dir,
        output_directory=out_dir,
        expected_cases=("linux-x64-abi3", "windows-x64-abi3"),
    )

    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.bundle.assemble_bundle(
            RecordingRunner(["1.2.3"]), release_configuration_factory(tmp_path), request
        )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_assemble_bundle_rejects_unexpected_wheel_directory(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    sdist_dir, wheels_dir, out_dir = _populate_inputs(
        tmp_path,
        wheels={
            "linux-x64-abi3": "example-1.2.3-cp310-abi3-manylinux_2_17_x86_64.whl",
            "stray-case": "example-1.2.3-cp310-abi3-win_amd64.whl",
        },
    )
    request = release_tools.model.BundleRequest(
        sdist_directory=sdist_dir,
        wheels_directory=wheels_dir,
        output_directory=out_dir,
        expected_cases=("linux-x64-abi3",),
    )

    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.bundle.assemble_bundle(
            RecordingRunner(["1.2.3"]), release_configuration_factory(tmp_path), request
        )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize(
    ("sdist_name", "wheel_name"),
    [
        ("other-1.2.3.tar.gz", "example-1.2.3-cp310-abi3-manylinux_2_17_x86_64.whl"),
        ("example-1.2.3.tar.gz", "example-9.9.9-cp310-abi3-manylinux_2_17_x86_64.whl"),
    ],
    ids=["wrong-name", "wrong-version"],
)
def test_assemble_bundle_rejects_mismatched_distribution_identity(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
    sdist_name: str,
    wheel_name: str,
) -> None:
    sdist_dir, wheels_dir, out_dir = _populate_inputs(
        tmp_path,
        sdist_name=sdist_name,
        wheels={"linux-x64-abi3": wheel_name},
    )
    _ = (sdist_dir / ".gitignore").write_text("*\n", encoding="utf-8")
    _ = (wheels_dir / "linux-x64-abi3" / ".gitignore").write_text("*\n", encoding="utf-8")
    request = release_tools.model.BundleRequest(
        sdist_directory=sdist_dir,
        wheels_directory=wheels_dir,
        output_directory=out_dir,
        expected_cases=("linux-x64-abi3",),
    )

    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.bundle.assemble_bundle(
            RecordingRunner(["1.2.3"]), release_configuration_factory(tmp_path), request
        )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_assemble_bundle_rejects_preexisting_bundle_output(
    release_tools: RenderedReleaseTools,
    release_configuration_factory: Callable[..., object],
    tmp_path: Path,
) -> None:
    sdist_dir, wheels_dir, out_dir = _populate_inputs(tmp_path)
    out_dir.mkdir(parents=True)
    (out_dir / "SHA256SUMS").write_text("stale\n", encoding="utf-8")
    request = release_tools.model.BundleRequest(
        sdist_directory=sdist_dir,
        wheels_directory=wheels_dir,
        output_directory=out_dir,
        expected_cases=("linux-x64-abi3",),
    )

    with pytest.raises(release_tools.errors.ArtifactError):
        release_tools.bundle.assemble_bundle(
            RecordingRunner(["1.2.3"]), release_configuration_factory(tmp_path), request
        )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
def test_bundle_request_rejects_duplicate_or_unsafe_cases(
    release_tools: RenderedReleaseTools,
    tmp_path: Path,
) -> None:
    for cases in ((), ("a", "a"), ("../escape",)):
        request = release_tools.model.BundleRequest(
            sdist_directory=tmp_path,
            wheels_directory=tmp_path,
            output_directory=tmp_path / "out",
            expected_cases=cases,
        )
        with pytest.raises(release_tools.errors.InvalidArgumentsError):
            request.validate()
