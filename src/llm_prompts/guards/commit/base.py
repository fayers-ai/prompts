"""base helpers of the commit guard."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

from cline_hooks.handlers.commands import (
    ParsedCommand,
    extract_commands,
    parse_command,
)

from llm_prompts.guards.shell.nodes import shell_nodes


def _parse(command: str, split: bool = False) -> list[ParsedCommand] | None:
    """Return the commands of a shell line, or None where it does not parse. With ``split``, a line that does not parse is split on its operators instead."""
    nodes = shell_nodes(command) or (parse_command(command) if split else None)
    return None if nodes is None else extract_commands(nodes)


def _root(workspace_roots: list[str]) -> str:
    """Return the directory a shell call starts in."""
    return workspace_roots[0] if workspace_roots else os.getcwd()


def _repo(directory: str) -> tuple[Path, Path] | None:
    """Return the top level and git directory of the repo holding the directory, or None."""
    result = subprocess.run(
        ["git", "-C", directory, "rev-parse", "--show-toplevel", "--absolute-git-dir"],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = result.stdout.splitlines()
    return (
        (Path(lines[0]), Path(lines[1]))
        if result.returncode == 0 and len(lines) == 2
        else None
    )
