from importlib import import_module

from dotenv import dotenv_values
from nox.registry import get

from tests.constants import REPO_FOLDER


_DEMOS_CACHE_FOLDER_VARIABLE = "COOKIECUTTER_ROBUST_PYTHON__DEMOS_CACHE_FOLDER"


def test_noxfile_does_not_expose_clear_cache() -> None:
    _ = import_module("noxfile")

    assert "clear-cache" not in get()


def test_default_environment_does_not_override_demos_cache_folder() -> None:
    default_environment: dict[str, str | None] = dotenv_values(REPO_FOLDER / ".env")

    assert _DEMOS_CACHE_FOLDER_VARIABLE not in default_environment
