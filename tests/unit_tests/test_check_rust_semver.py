import http.client
import io
import json
import urllib.error
from email.message import Message
from types import ModuleType

import pytest

from tests.plugins.release_tools import RecordingRunner
from tests.plugins.release_tools import RenderedReleaseTools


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


def _rust_module(release_tools: RenderedReleaseTools) -> ModuleType:
    assert release_tools.rust is not None
    return release_tools.rust


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test__has_stable_baseline_with_missing_crate(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rust = _rust_module(release_tools)

    def raise_not_found(*_arguments: object, **_options: object) -> object:
        raise urllib.error.HTTPError("https://crates.io", 404, "missing", Message(), None)

    monkeypatch.setattr(rust.urllib.request, "urlopen", raise_not_found)

    assert rust._has_stable_baseline("missing-crate", "test-user-agent") is False


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test__has_stable_baseline_with_explicit_null_stable_version(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rust = _rust_module(release_tools)
    monkeypatch.setattr(
        rust.urllib.request,
        "urlopen",
        lambda *_arguments, **_options: _crates_response(None),
    )

    assert rust._has_stable_baseline("prerelease-only", "test-user-agent") is False


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test__has_stable_baseline_rejects_missing_stable_version_field(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rust = _rust_module(release_tools)
    monkeypatch.setattr(
        rust.urllib.request,
        "urlopen",
        lambda *_arguments, **_options: io.BytesIO(b'{"crate": {}}'),
    )

    with pytest.raises(release_tools.errors.RustBaselineError):
        rust._has_stable_baseline("incomplete", "test-user-agent")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test__has_stable_baseline_rejects_non_not_found_http_error(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rust = _rust_module(release_tools)

    def raise_server_error(*_arguments: object, **_options: object) -> object:
        raise urllib.error.HTTPError("https://crates.io", 503, "unavailable", Message(), None)

    monkeypatch.setattr(rust.urllib.request, "urlopen", raise_server_error)

    with pytest.raises(release_tools.errors.RustBaselineError):
        rust._has_stable_baseline("unavailable", "test-user-agent")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize(
    "response",
    [
        io.BytesIO(b"not-json"),
        io.BytesIO(b"\xff"),
        _FailingResponse(OSError("read failed")),
        _FailingResponse(http.client.IncompleteRead(b"", 1)),
    ],
    ids=["malformed-json", "invalid-utf8", "read-io", "read-protocol"],
)
def test__has_stable_baseline_rejects_untrustworthy_response(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
    response: object,
) -> None:
    rust = _rust_module(release_tools)
    monkeypatch.setattr(
        rust.urllib.request,
        "urlopen",
        lambda *_arguments, **_options: response,
    )

    with pytest.raises(release_tools.errors.RustBaselineError):
        rust._has_stable_baseline("untrusted", "test-user-agent")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
def test__has_stable_baseline_rejects_transport_failure(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rust = _rust_module(release_tools)

    def raise_transport_error(*_arguments: object, **_options: object) -> object:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(rust.urllib.request, "urlopen", raise_transport_error)

    with pytest.raises(release_tools.errors.RustBaselineError):
        rust._has_stable_baseline("untrusted", "test-user-agent")


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize("baseline", ["missing", "unstable"])
def test_check_rust_semver_without_stable_baseline_skips_cargo_checker(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
    baseline: str,
) -> None:
    rust = _rust_module(release_tools)
    if baseline == "missing":

        def response(*_arguments: object, **_options: object) -> object:
            raise urllib.error.HTTPError("https://crates.io", 404, "missing", Message(), None)

    else:

        def response(*_arguments: object, **_options: object) -> object:
            return _crates_response(None)

    monkeypatch.setattr(rust.urllib.request, "urlopen", response)
    runner = RecordingRunner()

    rust.check_rust_semver(runner, release_tools.config.CONFIGURATION)

    assert runner.calls == []


@pytest.mark.parametrize("robust_demo__is_setup", [False], indirect=True)
@pytest.mark.parametrize("robust_demo__add_rust_extension", [True], indirect=True)
@pytest.mark.parametrize("robust_demo__publish_rust_package", [True], indirect=True)
@pytest.mark.parametrize("preinstalled", [False, True], ids=["installs-tool", "uses-existing-tool"])
def test_check_rust_semver_with_stable_baseline_runs_checker(
    release_tools: RenderedReleaseTools,
    monkeypatch: pytest.MonkeyPatch,
    preinstalled: bool,
) -> None:
    rust = _rust_module(release_tools)
    monkeypatch.setattr(
        rust.urllib.request,
        "urlopen",
        lambda *_arguments, **_options: _crates_response("1.2.3"),
    )
    monkeypatch.setattr(
        rust.shutil,
        "which",
        lambda _name: "/usr/bin/cargo-semver-checks" if preinstalled else None,
    )
    runner = RecordingRunner()

    rust.check_rust_semver(runner, release_tools.config.CONFIGURATION)

    expected_calls: list[tuple[object, ...]] = []
    if not preinstalled:
        expected_calls.append(("cargo", "install", "cargo-semver-checks", "--locked"))
    expected_calls.append(
        (
            "cargo",
            "semver-checks",
            "check-release",
            "--manifest-path",
            release_tools.config.CONFIGURATION.rust_core_manifest,
        )
    )
    assert runner.calls == expected_calls
