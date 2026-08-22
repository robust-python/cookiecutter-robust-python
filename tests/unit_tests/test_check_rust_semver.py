import importlib.util
import io
import json
import subprocess
import sys
import urllib.error
from email.message import Message
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest


def _load_semver_module(robust_demo: Path) -> ModuleType:
    module_name = "_rendered_check_rust_semver_for_tests"
    path = robust_demo / "scripts/check_rust_semver.py"
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        _ = sys.modules.pop(module_name, None)
    return module


def _crates_response(stable_version: object) -> io.BytesIO:
    return io.BytesIO(json.dumps({"crate": {"max_stable_version": stable_version}}).encode())


@pytest.fixture
def semver_module(robust_demo: Path) -> ModuleType:
    return _load_semver_module(robust_demo)


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test__has_stable_baseline_with_missing_crate(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def raise_not_found(*_arguments: object, **_options: object) -> object:
        raise urllib.error.HTTPError("https://crates.io", 404, "missing", Message(), None)

    monkeypatch.setattr(semver_module.urllib.request, "urlopen", raise_not_found)

    assert semver_module._has_stable_baseline("missing-crate") is False


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test__has_stable_baseline_without_stable_release(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(semver_module.urllib.request, "urlopen", lambda *_args, **_kwargs: _crates_response(None))

    assert semver_module._has_stable_baseline("prerelease-only") is False


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize("baseline", ["missing", "unstable"])
def test_main_without_stable_baseline_skips_cargo_checker(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    baseline: str,
) -> None:
    if baseline == "missing":

        def response(*_arguments: object, **_options: object) -> object:
            raise urllib.error.HTTPError("https://crates.io", 404, "missing", Message(), None)

    else:

        def response(*_arguments: object, **_options: object) -> object:
            return _crates_response(None)

    def unexpected_run(*_arguments: object, **_options: object) -> object:
        raise AssertionError("cargo-semver-checks must not run without a stable baseline")

    monkeypatch.setattr(semver_module.urllib.request, "urlopen", response)
    monkeypatch.setattr(semver_module.subprocess, "run", unexpected_run)

    assert semver_module.main() == 0


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize("failure", ["malformed", "transport"])
def test__has_stable_baseline_with_untrustworthy_response(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    if failure == "malformed":

        def response(*_arguments: object, **_options: object) -> object:
            return io.BytesIO(b'{"crate": {}}')

    else:

        def response(*_arguments: object, **_options: object) -> object:
            raise urllib.error.URLError("offline")

    monkeypatch.setattr(semver_module.urllib.request, "urlopen", response)
    error_type = cast("type[Exception]", semver_module.CratesIoResponseError)

    with pytest.raises(error_type):
        semver_module._has_stable_baseline("untrusted")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_main_with_stable_baseline_runs_cargo_checker(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    monkeypatch.setattr(semver_module.urllib.request, "urlopen", lambda *_args, **_kwargs: _crates_response("1.2.3"))

    def record_run(arguments: list[str], **_options: object) -> subprocess.CompletedProcess[str]:
        calls.append(tuple(arguments))
        return subprocess.CompletedProcess(arguments, 0)

    monkeypatch.setattr(semver_module.subprocess, "run", record_run)

    assert (semver_module.main(), calls) == (
        0,
        [
            (
                "cargo",
                "semver-checks",
                "check-release",
                "--manifest-path",
                str(semver_module._MANIFEST),
            )
        ],
    )
