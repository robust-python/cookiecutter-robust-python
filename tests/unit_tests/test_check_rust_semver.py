import http.client
import importlib.util
import io
import json
import subprocess
import urllib.error
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from types import ModuleType

import pytest


class _FailingResponse:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def __enter__(self) -> "_FailingResponse":
        return self

    def __exit__(self, *_arguments: object) -> None:
        return None

    def read(self) -> bytes:
        raise self.error


def _crates_response(stable_version: object) -> io.BytesIO:
    return io.BytesIO(json.dumps({"crate": {"max_stable_version": stable_version}}).encode())


@pytest.fixture
def semver_module(robust_demo: Path) -> ModuleType:
    script = robust_demo / "scripts" / "check-rust-semver.py"
    spec = importlib.util.spec_from_file_location(f"_check_rust_semver_{robust_demo.parent.name}", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_has_stable_baseline_with_missing_crate(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def raise_not_found(*_arguments: object, **_options: object) -> object:
        raise urllib.error.HTTPError("https://crates.io", 404, "missing", Message(), None)

    monkeypatch.setattr(semver_module.urllib.request, "urlopen", raise_not_found)

    assert semver_module.has_stable_baseline("missing-crate", "test-user-agent") is False


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_has_stable_baseline_with_explicit_null_stable_version(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        semver_module.urllib.request,
        "urlopen",
        lambda *_arguments, **_options: _crates_response(None),
    )

    assert semver_module.has_stable_baseline("prerelease-only", "test-user-agent") is False


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_has_stable_baseline_rejects_missing_stable_version_field(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        semver_module.urllib.request,
        "urlopen",
        lambda *_arguments, **_options: io.BytesIO(b'{"crate": {}}'),
    )

    with pytest.raises(semver_module.RustSemverError):
        semver_module.has_stable_baseline("incomplete", "test-user-agent")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_has_stable_baseline_rejects_non_not_found_http_error(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def raise_server_error(*_arguments: object, **_options: object) -> object:
        raise urllib.error.HTTPError("https://crates.io", 503, "unavailable", Message(), None)

    monkeypatch.setattr(semver_module.urllib.request, "urlopen", raise_server_error)

    with pytest.raises(semver_module.RustSemverError):
        semver_module.has_stable_baseline("unavailable", "test-user-agent")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize(
    "response_factory",
    [
        lambda: io.BytesIO(b"not-json"),
        lambda: io.BytesIO(b"\xff"),
        lambda: _FailingResponse(OSError("read failed")),
        lambda: _FailingResponse(http.client.IncompleteRead(b"", 1)),
    ],
    ids=["malformed-json", "invalid-utf8", "read-io", "read-protocol"],
)
def test_has_stable_baseline_rejects_untrustworthy_response(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    response_factory: Callable[[], object],
) -> None:
    monkeypatch.setattr(
        semver_module.urllib.request,
        "urlopen",
        lambda *_arguments, **_options: response_factory(),
    )

    with pytest.raises(semver_module.RustSemverError):
        semver_module.has_stable_baseline("untrusted", "test-user-agent")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_has_stable_baseline_rejects_transport_failure(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def raise_transport_error(*_arguments: object, **_options: object) -> object:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(semver_module.urllib.request, "urlopen", raise_transport_error)

    with pytest.raises(semver_module.RustSemverError):
        semver_module.has_stable_baseline("untrusted", "test-user-agent")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize("baseline", ["missing", "unstable"])
def test_check_rust_semver_without_stable_baseline_skips_cargo_checker(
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

    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(semver_module.urllib.request, "urlopen", response)
    monkeypatch.setattr(semver_module.subprocess, "run", lambda cmd, **_kw: calls.append(tuple(cmd)))

    assert semver_module.main([]) == 0
    assert calls == []


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize("preinstalled", [False, True], ids=["installs-tool", "uses-existing-tool"])
def test_check_rust_semver_with_stable_baseline_runs_checker(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    preinstalled: bool,
) -> None:
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        semver_module.urllib.request,
        "urlopen",
        lambda *_arguments, **_options: _crates_response("1.2.3"),
    )
    monkeypatch.setattr(
        semver_module.shutil,
        "which",
        lambda _name: "/usr/bin/cargo-semver-checks" if preinstalled else None,
    )
    monkeypatch.setattr(semver_module.subprocess, "run", lambda cmd, **_kw: calls.append(tuple(cmd)))

    assert semver_module.main([]) == 0

    expected_calls: list[tuple[object, ...]] = []
    if not preinstalled:
        expected_calls.append(("cargo", "install", "cargo-semver-checks", "--locked"))
    expected_calls.append(
        (
            "cargo",
            "semver-checks",
            "check-release",
            "--manifest-path",
            str(semver_module.RUST_CORE_MANIFEST),
        )
    )
    assert calls == expected_calls


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_check_rust_semver_main_returns_exit_2_on_cargo_failure(
    semver_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(semver_module, "has_stable_baseline", lambda: True)
    monkeypatch.setattr(semver_module.shutil, "which", lambda _name: "/usr/bin/cargo-semver-checks")

    def fail_cargo(*_args: object, **_kwargs: object) -> object:
        raise subprocess.CalledProcessError(1, ["cargo"])

    monkeypatch.setattr(semver_module.subprocess, "run", fail_cargo)

    assert semver_module.main([]) == 2
    assert "cargo semver-checks failed" in capsys.readouterr().err


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test_check_rust_semver_rejects_unknown_cli_arguments(semver_module: ModuleType) -> None:
    with pytest.raises(SystemExit) as failure:
        _ = semver_module.main(["--unknown-flag"])
    assert failure.value.code == 2
