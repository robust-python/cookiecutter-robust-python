"""{{cookiecutter.friendly_name}}."""{% if cookiecutter.add_rust_extension %}

from ._native import sum_as_string


__all__ = ["sum_as_string"]
{%- endif %}
