from pathlib import Path

import pytest
import toml


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_workspace_members(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/Cargo.toml")

    assert manifest["workspace"]["members"] == ["core", "python"]


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_workspace_version(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/Cargo.toml")

    assert manifest["workspace"]["package"]["version"] == "0.0.0"


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_core_name_mapping(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/core/Cargo.toml")

    assert (manifest["package"]["name"], manifest["lib"]["name"]) == (
        "robust-python-demo-maturin-core",
        "robust_python_demo_maturin_core",
    )


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
def test_rust_python_binding_name_mapping(robust_demo: Path) -> None:
    manifest = toml.load(robust_demo / "rust/python/Cargo.toml")

    assert (manifest["package"]["name"], manifest["lib"]["name"]) == (
        "robust-python-demo-maturin-python",
        "robust_python_demo_maturin",
    )
    assert manifest["lib"]["test"] is False


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [False, True], indirect=True)
def test_rust_core_publish_flag(robust_demo: Path, robust_demo__publish_rust_package: bool) -> None:
    manifest = toml.load(robust_demo / "rust/core/Cargo.toml")

    assert manifest["package"]["publish"] is robust_demo__publish_rust_package


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_python_abi", ["abi3", "cpython"], indirect=True)
def test_rust_python_abi_features(robust_demo: Path, robust_demo__rust_python_abi: str) -> None:
    manifest = toml.load(robust_demo / "rust/python/Cargo.toml")
    features = manifest["dependencies"]["pyo3"]["features"]
    expected = ["extension-module", "abi3-py310"] if robust_demo__rust_python_abi == "abi3" else ["extension-module"]

    assert features == expected


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_project_name", ["acme-engine-core"], indirect=True)
@pytest.mark.parametrize("robust_demo__rust_package_name", ["acme_engine_core"], indirect=True)
def test_rust_workspace_custom_name_dependency(robust_demo: Path) -> None:
    binding_manifest = toml.load(robust_demo / "rust/python/Cargo.toml")

    assert binding_manifest["dependencies"]["acme_engine_core"] == {
        "package": "acme-engine-core",
        "path": "../core",
    }
