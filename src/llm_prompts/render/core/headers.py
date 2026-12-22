"""Parser for the structured header lines of pi extensions and fai mods."""

from __future__ import annotations

import re
from typing import NamedTuple

from fai_core import ToolRole

_LINE = re.compile(r"^//\s*(Tools|Commands|Features|Keys):[ \t]*(.*)$", re.MULTILINE)
_GROUP = re.compile(r"\(\s*(params|role)\s*:([^)]*)\)")


class Tool(NamedTuple):
    """A tool named in a header."""

    name: str
    params: tuple[str, ...]
    role: ToolRole | None


class Header(NamedTuple):
    """The tools, commands, features and keys named in a header."""

    tools: tuple[Tool, ...]
    commands: tuple[str, ...]
    features: tuple[str, ...]
    keys: tuple[str, ...]


def _split_items(value: str) -> list[str]:
    """Split a header line on commas outside brackets.

    Args:
        value: Text after the ``Kind:`` prefix of a header line.

    Returns:
        The non-empty items, stripped.
    """
    items: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(value):
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(depth - 1, 0)
        elif char == "," and depth == 0:
            items.append(value[start:index])
            start = index + 1
    items.append(value[start:])
    return [item.strip() for item in items if item.strip()]


def _parse_tool(item: str) -> Tool:
    """Parse one tool item.

    Args:
        item: A tool item such as ``fork (params: agent, model)``.

    Returns:
        The tool with its params and role.

    Raises:
        ValueError: When the role is not a ``ToolRole`` value.
    """
    params: tuple[str, ...] = ()
    role: ToolRole | None = None
    for kind, text in _GROUP.findall(item):
        if kind == "params":
            params = tuple(part.strip() for part in text.split(",") if part.strip())
            continue
        value = text.strip()
        try:
            role = ToolRole(value)
        except ValueError:
            msg = f"{value!r} is not a ToolRole value in tool item {item!r}"
            raise ValueError(msg) from None
    return Tool(item.split(maxsplit=1)[0], params, role)


def parse_header(text: str) -> Header:
    """Parse the Tools, Commands, Features and Keys header lines.

    Args:
        text: File text whose header lines are read.

    Returns:
        The items of each kind, empty where no line of that kind exists.

    Raises:
        ValueError: When a tool role is not a ``ToolRole`` value.
    """
    items: dict[str, list[str]] = {
        "Tools": [],
        "Commands": [],
        "Features": [],
        "Keys": [],
    }
    for kind, value in _LINE.findall(text):
        items[kind].extend(_split_items(value))
    return Header(
        tuple(_parse_tool(item) for item in items["Tools"]),
        tuple(item.split(maxsplit=1)[0] for item in items["Commands"]),
        tuple(item.split(maxsplit=1)[0] for item in items["Features"]),
        tuple(item.split(maxsplit=1)[0] for item in items["Keys"]),
    )
