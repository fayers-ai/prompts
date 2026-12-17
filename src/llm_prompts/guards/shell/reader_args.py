"""Read-command argument helpers for the full-read guard."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand

SEARCHERS = frozenset({"grep", "rg"})
_PATTERN_READERS = SEARCHERS | {"sed", "awk"}
_PATTERN_FLAGS = frozenset({"-e", "-f", "--regexp", "--file", "--expression"})
_NO_CONTENT_FLAGS = frozenset(
    {"--files-with-matches", "--files-without-match", "--count", "--quiet"}
)
_NO_CONTENT_LETTERS = {"grep": frozenset("lLcq"), "rg": frozenset("lcq")}


def file_args(cmd: ParsedCommand) -> list[str]:
    """Return the arguments that name files, leaving out a leading pattern or script.

    Returns:
        The arguments that name files.
    """
    skips_pattern = cmd.name in _PATTERN_READERS and not _PATTERN_FLAGS & {*cmd.flags}
    return cmd.args[1:] if skips_pattern else cmd.args


def edits_in_place(flags: list[str]) -> bool:
    """Report sed options that write the file instead of printing it.

    Returns:
        Whether a flag edits in place.
    """
    return any(
        flag.startswith("--in-place")
        or (flag[:1] == "-" and flag[1:2] != "-" and "i" in flag[1:])
        for flag in flags
    )


def shows_no_content(name: str, flags: list[str]) -> bool:
    """Report grep or rg options that print only file names, counts or nothing.

    Returns:
        Whether a flag hides content.
    """
    return any(
        flag in _NO_CONTENT_FLAGS
        or (
            flag[:1] == "-"
            and flag[1:2] != "-"
            and _NO_CONTENT_LETTERS[name] & {*flag[1:]}
        )
        for flag in flags
    )
