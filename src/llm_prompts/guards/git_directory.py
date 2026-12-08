"""Where a shell line's git call runs, and what kind of checkout that is."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from cline_hooks.handlers.search_scope import effective_cwd

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand

IN_PROGRESS = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD")
_CHECKOUT_LINES = 3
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


def checkout(directory: str) -> tuple[Path, Path, Path] | None:
    """Return the top level, git directory and common git directory of the repo holding the directory, or None."""
    result = subprocess.run(
        [
            "git",
            "-C",
            directory,
            "rev-parse",
            "--show-toplevel",
            "--absolute-git-dir",
            "--git-common-dir",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = result.stdout.splitlines()
    if result.returncode != 0 or len(lines) != _CHECKOUT_LINES:
        return None
    return Path(lines[0]), Path(lines[1]), Path(directory, lines[2]).resolve()


def is_primary(directory: str) -> Path | None:
    """Return the top level of the repo holding the directory where it is the primary checkout, else None.

    A repo with no remote has no shared main to protect, so it has no primary checkout.
    """
    checkout_dirs = checkout(directory)
    if checkout_dirs is None:
        return None
    toplevel, git_dir, common = checkout_dirs
    if git_dir != common or any((git_dir / marker).exists() for marker in IN_PROGRESS):
        return None
    return toplevel if _git_lines(directory, "remote") else None


def is_linked_worktree(directory: str) -> bool:
    """Report whether the directory is inside a linked git worktree."""
    checkout_dirs = checkout(directory)
    return checkout_dirs is not None and checkout_dirs[1] != checkout_dirs[2]


_PLAIN_PUSH_OPTIONS = {"-u", "--set-upstream", "-q", "--quiet", "-v", "--verbose"}


def _git_lines(directory: str, *args: str) -> list[str] | None:
    """Return the output lines of a git call in the directory, None when it fails."""
    result = subprocess.run(
        ["git", "-C", directory, *args], capture_output=True, text=True, check=False
    )
    return result.stdout.splitlines() if result.returncode == 0 else None


def _primary_branch(directory: str, remote: str) -> str | None:
    """Return the branch the remote's HEAD names, else its main, mainline or master branch."""
    head = _git_lines(
        directory, "symbolic-ref", "--short", f"refs/remotes/{remote}/HEAD"
    )
    if head:
        return head[0].removeprefix(f"{remote}/")
    return next(
        (
            name
            for name in ("main", "mainline", "master")
            if _git_lines(
                directory,
                "rev-parse",
                "-q",
                "--verify",
                f"refs/remotes/{remote}/{name}",
            )
        ),
        None,
    )


def resets_to_landed_upstream(words: list[str], directory: str) -> bool:
    """Report whether a hard or keep reset to the upstream from a clean tree drops only commits the upstream holds by patch id."""
    args = words[subcommand_at(words) + 1 :]
    options = {word for word in args if word.startswith("-")}
    positional = [word for word in args if not word.startswith("-")]
    if options not in ({"--hard"}, {"--keep"}) or len(positional) != 1:
        return False
    target = _git_lines(
        directory, "rev-parse", "-q", "--verify", f"{positional[0]}^{{commit}}"
    )
    upstreams = [
        _git_lines(directory, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}")
        for ref in ("@{u}", "refs/llm-prompts/upstream")
    ]
    if not target or target not in upstreams:
        return False
    if _git_lines(directory, "status", "--porcelain", "--untracked-files=all") != []:
        return False
    cherry = _git_lines(directory, "cherry", target[0], "HEAD")
    return cherry is not None and all(line.startswith("- ") for line in cherry)


def pushes_fast_forwarded_head(words: list[str], directory: str) -> bool:
    """Report whether a plain push of the primary branch from a clean tree sends only commits a fast-forward merge or pull brought in."""
    args = words[subcommand_at(words) + 1 :]
    options = {word for word in args if word.startswith("-")}
    positional = [word for word in args if not word.startswith("-")]
    branch = (_git_lines(directory, "symbolic-ref", "--short", "-q", "HEAD") or [""])[0]
    remote = (
        positional[0]
        if positional
        else (_git_lines(directory, "config", f"branch.{branch}.remote") or ["origin"])[
            0
        ]
    )
    primary = _primary_branch(directory, remote)
    if not options <= _PLAIN_PUSH_OPTIONS or not branch or branch != primary:
        return False
    targets = {primary, f"refs/heads/{primary}"}
    for refspec in positional[1:]:
        source, colon, target = refspec.partition(":")
        if source not in {"HEAD", branch} or (colon and target not in targets):
            return False
    upstream = _git_lines(directory, "rev-parse", "--abbrev-ref", "@{u}") or [""]
    if not positional[1:] and (
        upstream[0] != f"{remote}/{primary}"
        or _git_lines(directory, "config", "push.default") == ["matching"]
    ):
        return False
    if _git_lines(directory, "status", "--porcelain", "--untracked-files=all") != []:
        return False
    outgoing = set(
        _git_lines(directory, "rev-list", "HEAD", "--not", "--remotes") or []
    )
    landed = [
        message
        for commit, _, message in (
            line.partition(" ")
            for line in _git_lines(directory, "log", "-g", "--format=%H %gs", "HEAD")
            or []
        )
        if commit in outgoing
    ]
    return bool(landed) and all(
        message.startswith(("merge ", "pull")) and message.endswith(": Fast-forward")
        for message in landed
    )
