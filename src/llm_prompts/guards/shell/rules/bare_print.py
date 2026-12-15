"""Decide whether a shell command is one bare print of literal text."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand


_EXPANSION_MARKERS = ("$", "`")


def is_bare_print(cmd: ParsedCommand, all_commands: list[ParsedCommand]) -> bool:
    """Return True when the whole call is one print of literal text that goes to the terminal.

    A print is not bare when it sits inside a loop or another compound statement, which puts its
    name after the start of the line, or when a word holds a variable or a command substitution.
    """
    return (
        len(all_commands) == 1
        and not cmd.redirect_outputs
        and cmd.name_end == len(cmd.typed_name)
        and not any(
            marker in word for word in cmd.words for marker in _EXPANSION_MARKERS
        )
    )
