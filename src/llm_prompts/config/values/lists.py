"""Config settings that hold a list of strings: parse, show and check them."""

from __future__ import annotations

import re
import tomllib

import tomlkit


def as_list(value: object) -> list[str]:
    """Return a list setting's value as a list.

    The older string form is split at commas and spaces.
    """
    if isinstance(value, str):
        return [item for item in re.split(r"[\s,]+", value) if item]
    return [str(item) for item in value] if isinstance(value, (list, tuple)) else []


def is_names(value: object) -> bool:
    """Return whether ``value`` is a list of strings, or the older string form."""
    return isinstance(value, str) or (
        isinstance(value, list) and all(isinstance(item, str) for item in value)
    )


def whole_numbers(value: object) -> list[int] | None:
    """Return ``value`` as whole numbers of at least 1.

    The older string form is split at commas and spaces.

    Returns:
        The numbers, or None unless ``value`` is a list of them or that string.
    """
    if isinstance(value, str):
        parts = as_list(value)
        if not all(part.isdigit() for part in parts):
            return None
        value = [int(part) for part in parts]
    if not isinstance(value, (list, tuple)) or not all(
        type(item) is int and item >= 1 for item in value
    ):
        return None
    return list(value)


def parse_list(
    name: str, text: str, default: tuple[object, ...] = ()
) -> list[str] | list[int]:
    """Return ``text``, a TOML array or items split by commas or spaces, as a list.

    A ``default`` of whole numbers makes it a list of whole numbers of at least 1.

    Raises:
        ValueError: When the text is not that kind of list.
    """
    if default and all(type(item) is int for item in default):
        try:
            value = tomllib.loads(f"value = {text}")["value"]
        except tomllib.TOMLDecodeError:
            value = text
        numbers = whole_numbers(value)
        if numbers is None:
            raise ValueError(f"{name} must be a list of whole numbers of at least 1")
        return numbers
    if not text.startswith("["):
        return as_list(text)
    try:
        value = tomllib.loads(f"value = {text}")["value"]
    except tomllib.TOMLDecodeError:
        value = None
    if not isinstance(value, list) or not is_names(value):
        raise ValueError(f"{name} must be a list of strings")
    return value


def toml_value(value: object) -> str:
    """Return a setting's ``value`` as the settings report shows it.

    A list shows as a TOML array, a boolean in TOML case.
    """
    if isinstance(value, (list, tuple)):
        return str(tomlkit.item(list(value)).as_string())
    return str(value).lower() if isinstance(value, bool) else str(value)


def list_errors(names: list[str], config: dict[str, object]) -> list[str]:
    """Return an error for each list setting in ``names`` set to a non-list.

    Each setting in ``names`` holds strings.
    """
    errors = []
    for name in names:
        table_name, key = name.split(".")
        table = config.get(table_name)
        if isinstance(table, dict) and key in table and not is_names(table[key]):
            errors.append(f"{name} must be a list of strings")
    return errors
