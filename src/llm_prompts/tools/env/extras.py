"""Package extras a `[[tools]]` entry lists, such as ``extras = ["semantic"]``."""

from __future__ import annotations

import re
import tomllib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path


def suffix(tool: dict[str, Any]) -> str:
    """Return the ``[a,b]`` suffix that installs a tool with its extras, or ``""``."""
    names = ",".join(tool.get("extras", []))
    return f"[{names}]" if names else ""


def requirement(source: str, tool: dict[str, Any], *, name: str, kind: str) -> str:
    """Return an install source with the tool's extras after its package name.

    Args:
        source: The install source, as uv takes it.
        tool: The `[[tools]]` entry.
        name: The tool's package name, for a bare URL source.
        kind: ``"path"`` for a local path, ``"index"`` for an index requirement such
            as ``pkg>=1.0``, else ``"url"``.

    Returns:
        The source with the extras, such as ``pkg[semantic] @ git+https://...``.
    """
    extras = suffix(tool)
    if not extras or kind == "path":
        return source + extras
    if kind == "url" and " @ " not in source:
        return f"{name}{extras} @ {source}"
    match = re.match(r"\s*[A-Za-z0-9][A-Za-z0-9._-]*", source)
    return (
        source + extras
        if match is None
        else source[: match.end()] + extras + source[match.end() :]
    )


def errors(entry: dict[str, Any], label: str) -> list[str]:
    """Return the problem with an entry's ``extras``, when it is not a list of names."""
    names = entry.get("extras", [])
    valid = isinstance(names, list) and all(
        isinstance(name, str) and name.strip() for name in names
    )
    return [] if valid else [f"{label} extras must be a list of names"]


def missing(receipt: Path, wanted: dict[str, list[str]]) -> bool:
    """Check if a uv tool receipt lacks an extra that a package should have.

    Args:
        receipt: The env's ``uv-receipt.toml``.
        wanted: The extras each package name should have.

    Returns:
        True if the receipt is readable and lacks one of the extras.
    """
    try:
        requirements = tomllib.loads(receipt.read_text(encoding="utf-8"))["tool"][
            "requirements"
        ]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return False
    installed: dict[str, set[str]] = {}
    for requirement in requirements:
        installed.setdefault(str(requirement["name"]), set()).update(
            requirement.get("extras", [])
        )
    return any(
        not set(names) <= installed.get(name, set()) for name, names in wanted.items()
    )
