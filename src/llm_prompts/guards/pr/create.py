"""Detection of `gh pr create` calls."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.guards.commit.base import _parse
from llm_prompts.guards.push.submission import asks_help

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand


def opens_pr(cmd: ParsedCommand) -> bool:
    """Whether the call is `gh pr create`, not a help call.

    Returns:
        True where the call is `gh pr create` without a help flag.
    """
    return (
        cmd.name == "gh"
        and cmd.words[:2] == ["pr", "create"]
        and not asks_help(cmd.name, cmd.words, 2)
    )


def creates_pr(command: str) -> bool:
    """Report whether a shell line runs `gh pr create`.

    Returns:
        True where any command of the line is `gh pr create`.
    """
    return any(opens_pr(cmd) for cmd in parse_line(command))


def parse_line(command: str) -> list[ParsedCommand]:
    """Return the commands of a shell line.

    Splits on its operators where the line does not parse.

    Returns:
        The parsed commands, empty where nothing parses.
    """
    return _parse(command, split=True) or []
