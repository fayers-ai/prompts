"""Fill missing nested defaults into a user config."""

from typing import Any


def fill_nested_defaults(current: dict[str, Any], defaults: dict[str, Any]) -> bool:
    """Add the nested ``defaults`` keys ``current`` lacks; a value ``current`` has wins.

    Returns:
        Whether any key was added.
    """
    changed = False
    for key, value in defaults.items():
        if key not in current:
            current[key] = value
            changed = True
        elif isinstance(value, dict) and isinstance(current[key], dict):
            changed |= fill_nested_defaults(current[key], value)
    return changed
