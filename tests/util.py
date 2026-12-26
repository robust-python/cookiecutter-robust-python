"""Module containing utility functions used by tests."""

import importlib.util
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import nox
import nox.registry

from tests.constants import COOKIECUTTER_FOLDER


if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def load_toml(path: Path) -> dict[str, Any]:
    """Load one TOML 1.0 document (supporting PEP 735 mixed dependency-group arrays)."""
    return tomllib.loads(path.read_text(encoding="utf-8"))


def templates_matching(pattern: str) -> list[Path]:
    """Return a list of relative file paths matching the given pattern."""
    return [path.relative_to(COOKIECUTTER_FOLDER) for path in COOKIECUTTER_FOLDER.glob(pattern)]


@contextmanager
def loaded_rendered_noxfile(
    rendered_project: Path, *, module_prefix: str = "_rendered_noxfile"
) -> Iterator[ModuleType]:
    """Load one rendered noxfile.py in registry and environment isolation."""
    module_name = f"{module_prefix}_{rendered_project.parent.name}"
    spec = importlib.util.spec_from_file_location(module_name, rendered_project / "noxfile.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    registry = nox.registry._REGISTRY
    previous_registry = registry.copy()
    previous_venv_backend = nox.options.default_venv_backend
    compatibility_variable = "PYO3_USE_ABI3_FORWARD_COMPATIBILITY"
    previous_compatibility = os.environ.get(compatibility_variable)
    registry.clear()
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        _ = sys.modules.pop(module_name, None)
        registry.clear()
        registry.update(previous_registry)
        nox.options.default_venv_backend = previous_venv_backend
        if previous_compatibility is None:
            _ = os.environ.pop(compatibility_variable, None)
        else:
            os.environ[compatibility_variable] = previous_compatibility


def registered_nox_sessions(rendered_project: Path) -> set[str]:
    """Load rendered noxfile.py in isolation and return all registered base session names."""
    with loaded_rendered_noxfile(rendered_project, module_prefix="_rendered_noxfile_contract"):
        return set(nox.registry.get())


def normalize_ci_session_name(raw_name: str) -> str:
    """Strip dynamic version suffixes like -${{ matrix.python }} or -$PYTHON_VERSION."""
    for marker in ("-${{", "-$"):
        if marker in raw_name:
            return raw_name.split(marker, maxsplit=1)[0]
    for prefix in ("test-python-", "typecheck-python-"):
        if raw_name.startswith(prefix):
            return prefix.removesuffix("-")
    return raw_name
