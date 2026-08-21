"""Cookiecutter hook that validates names before template generation.

{%- set min_minor = cookiecutter.min_python_version.split('.')[1] | int %}
{%- set max_minor = cookiecutter.max_python_version.split('.')[1] | int %}
{%- set versions = [] %}
{%- for i in range(min_minor, max_minor + 1) %}
  {%- set _ = versions.append("3." + (i|string)) %}
{%- endfor %}

{{ cookiecutter.update({
    "_min_python_version_minor_int": min_minor,
    "_max_python_version_minor_int": max_minor,
    "python_versions": versions
}) }}
"""

import keyword
import re


PACKAGE_NAME = {{ cookiecutter.package_name | tojson }}
ADD_RUST_EXTENSION = {% if cookiecutter.add_rust_extension %}True{% else %}False{% endif %}
RUST_PROJECT_NAME = {{ cookiecutter.rust_project_name | tojson }}
RUST_PACKAGE_NAME = {{ cookiecutter.rust_package_name | tojson }}
RUST_VERSION = {{ cookiecutter.rust_version | tojson }}
_RUST_PROJECT_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
_RUST_IDENTIFIER_PATTERN = re.compile(r"^[a-z_][a-z0-9_]*$")
_RUST_VERSION_PATTERN = re.compile(r"^[1-9][0-9]*\.[0-9]+$")
_MINIMUM_RUST_VERSION = (1, 83)
_RUST_KEYWORDS = {
    "as",
    "async",
    "await",
    "break",
    "const",
    "continue",
    "crate",
    "dyn",
    "else",
    "enum",
    "extern",
    "false",
    "fn",
    "for",
    "if",
    "impl",
    "in",
    "let",
    "loop",
    "match",
    "mod",
    "move",
    "mut",
    "pub",
    "ref",
    "return",
    "self",
    "Self",
    "static",
    "struct",
    "super",
    "trait",
    "true",
    "type",
    "union",
    "unsafe",
    "use",
    "where",
    "while",
}


def validate_python_package_name(value: str) -> None:
    """Require a usable Python import identifier."""
    if not value.isidentifier() or keyword.iskeyword(value):
        raise ValueError(f"package_name must be a non-keyword Python identifier, got {value!r}.")


def validate_rust_names(project_name: str, package_name: str) -> None:
    """Require matching Cargo package and Rust crate identifier forms."""
    if len(project_name) > 64:
        raise ValueError("rust_project_name must contain at most 64 characters.")
    if _RUST_PROJECT_PATTERN.fullmatch(project_name) is None:
        raise ValueError(
            f"rust_project_name must be lowercase and hyphenated with no empty segments, got {project_name!r}."
        )
    if _RUST_IDENTIFIER_PATTERN.fullmatch(package_name) is None or package_name in _RUST_KEYWORDS:
        raise ValueError(f"rust_package_name must be a non-keyword Rust identifier, got {package_name!r}.")
    expected = project_name.replace("-", "_")
    if package_name != expected:
        raise ValueError(f"rust_package_name must be {expected!r}, the identifier form of rust_project_name.")


def validate_rust_version(value: str) -> None:
    """Require an MSRV supported by the generated PyO3 dependency."""
    if _RUST_VERSION_PATTERN.fullmatch(value) is None:
        raise ValueError(f"rust_version must use Cargo's major.minor form, got {value!r}.")
    parsed = tuple(int(part) for part in value.split("."))
    if parsed < _MINIMUM_RUST_VERSION:
        minimum = ".".join(str(part) for part in _MINIMUM_RUST_VERSION)
        raise ValueError(f"rust_version must be at least {minimum} for PyO3 0.29, got {value!r}.")


validate_python_package_name(PACKAGE_NAME)
if ADD_RUST_EXTENSION:
    validate_rust_names(RUST_PROJECT_NAME, RUST_PACKAGE_NAME)
    validate_rust_version(RUST_VERSION)
