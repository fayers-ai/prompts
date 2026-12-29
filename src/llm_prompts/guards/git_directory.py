"""Where a shell line's git call runs."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from cline_hooks.handlers.search_scope import effective_cwd

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand

IN_PROGRESS = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD")
_GIT_VALUE_OPTIONS = (
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--config-env",
)


def subcommand_at(words: list[str]) -> int:
    """Return the index of the git subcommand in the words after `git`, past the global options and their values."""
    index = 0
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in _GIT_VALUE_OPTIONS else 1
    return index


def git_directory(commands: list[ParsedCommand], index: int, roots: list[str]) -> str:
    """Return the directory the command at ``index`` runs git in, following each ``-C``, ``--work-tree`` and ``--git-dir`` option before the subcommand, as git does."""
    directory = effective_cwd(commands, index, roots[0] if roots else os.getcwd())
    words = iter(commands[index].words)
    for word in words:
        if not word.startswith("-"):
            break
        option, _, attached = word.partition("=")
        if option in _GIT_VALUE_OPTIONS and not attached:
            attached = next(words, "")
        if word.startswith("-C") and option != "-C":
            option, attached = "-C", word[2:]
        if option == "-C" or option == "--work-tree":
            directory = os.path.join(
                directory, os.path.expandvars(os.path.expanduser(attached))
            )
        elif option == "--git-dir":
            directory = os.path.dirname(
                os.path.join(
                    directory, os.path.expandvars(os.path.expanduser(attached))
                )
            )
    return directory
