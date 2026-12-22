"""Check that each fai mod module names its tools and commands in its header."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from llm_prompts.render.core.headers import parse_header

if TYPE_CHECKING:
    from pathlib import Path

_NAME = r"""['"`]([^'"`]+)['"`]"""
_TOOL = re.compile(r"\$\.tool\.register\(\s*\{\s*name:\s*" + _NAME)
_COMMAND = re.compile(r"\$\.command\.register\(\s*\{\s*name:\s*" + _NAME)
_SUBMIT = re.compile(
    r"\bon\(\s*['\"]prompt\.submit['\"]\s*,\s*\{[^}]*?\bcommand:\s*" + _NAME
)


def find_missing_mod_headers(hooks_dir: Path) -> list[str]:
    """List each tool or command a mod module registers but its header lacks.

    Args:
        hooks_dir: The folder of fai mod modules, searched with its subfolders.

    Returns:
        One line per missing item, naming the module path under ``hooks_dir``.
    """
    missing: list[str] = []
    for path in sorted(hooks_dir.rglob("*.js")):
        text = path.read_text()
        header = parse_header(text)
        module = path.relative_to(hooks_dir).as_posix()
        tools = {tool.name for tool in header.tools}
        missing.extend(
            f"{module}: tool {name} is not named in its header"
            for name in _TOOL.findall(text)
            if name not in tools
        )
        commands = {
            f"/{name}" for name in (*_COMMAND.findall(text), *_SUBMIT.findall(text))
        }
        missing.extend(
            f"{module}: command {command} is not named in its header"
            for command in sorted(commands - set(header.commands))
        )
    return missing
