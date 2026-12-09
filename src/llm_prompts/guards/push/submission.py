"""The submission commands, such as git push, that need a test run."""

from __future__ import annotations

from functools import cache
from pathlib import Path
import shlex
from typing import TYPE_CHECKING

from cline_hooks.handlers.commands import is_read_only_git

from llm_prompts.guards.git_directory import subcommand_at

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand

_PROMPTS = Path(__file__).parent.parent.parent / "prompts"


def prompt_roots() -> list[Path]:
    """Return the prompt directories, overlays first, then core."""
    from llm_prompts.install import _discover_overlay_paths

    return [*_discover_overlay_paths(quiet=True), _PROMPTS]


def asks_help(words: list[str], position: int) -> bool:
    """Return whether `-h` comes right after the verb or `--help` anywhere after it."""
    return words[position : position + 1] == ["-h"] or "--help" in words[position:]


@cache
def submissions() -> list[tuple[str, str, list[str]]]:
    """Return each submission command of test-gates.json with its name and arguments."""
    from llm_prompts.render.overlay import merged_submissions

    return [
        (entry, words[0], words[1:])
        for entry in merged_submissions(prompt_roots())
        for words in [shlex.split(entry)]
    ]


def submission(cmd: ParsedCommand) -> str | None:
    """Return the submission command of test-gates.json the call runs, or None."""
    words = cmd.words[subcommand_at(cmd.words) :] if cmd.name == "git" else cmd.words
    for entry, name, args in submissions():
        if (
            cmd.name == name
            and words[: len(args)] == args
            and not asks_help(words, len(args))
            and not (name == "git" and is_read_only_git(cmd))
        ):
            return entry
    return None
