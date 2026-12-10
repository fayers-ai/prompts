"""Cline-hooks plugin that blocks agent changes to a repo's primary checkout."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers.commands import ParsedCommand, is_read_only_git

from .commit_guard import opens_pr, parse_line
from .gate import GatePlugin
from .git_directory import (
    git_directory,
    is_primary,
    pushes_fast_forwarded_head,
    resets_to_landed_upstream,
)
from .push.submission import asks_help

if TYPE_CHECKING:
    import logging
    from pathlib import Path

_PRIMARY_BLOCKED = {
    "commit",
    "reset",
    "cherry-pick",
    "rebase",
    "revert",
    "am",
    "merge",
    "pull",
    "stash",
    "push",
}
_FF_ONLY = {"merge", "pull"}
_STASH_RESTORES = {"pop", "apply"}
_PRIMARY_MESSAGE = (
    "A fork or delegate MUST NOT change the primary checkout. Work in a worktree:"
    " `git worktree add -b <login>/<slug> ../<repo>-worktrees/<slug> origin/HEAD`."
    " Land it through the repo's PR or review flow."
    " Where the repo or user opts in to local landing, rebase it onto the default branch there,"
    " then run `git merge --ff-only <branch>` here,"
    " then `git worktree remove <path> && git branch -d <branch>`."
    " Where this checkout has uncommitted changes, wrap the merge in one shell line:"
    " `git stash push -u && git merge --ff-only <branch> && git stash pop`."
)
_SYNC = " In llm-prompts, cline-hooks and mcp-memory, land with `llm-prompts contribute sync`."
_PRIMARY_TAIL = (
    " To drop unpushed commits whose patches already landed upstream, run `git reset --hard @{u}` from a clean tree."
    " MUST NOT retry this command: it stays blocked."
    " The main session may change this checkout."
)


def _primary_message(toplevel: Path) -> str:
    """Return the block, naming `contribute sync` only in a repo it manages."""
    from llm_prompts.common.exit_reason import ExitReason
    from llm_prompts.github.api import base_repo
    from llm_prompts.tools.repos import OWNER, REPO_NAMES

    try:
        owner, name = base_repo(toplevel)
    except ExitReason:
        owner = name = ""
    managed = owner == OWNER and name in REPO_NAMES
    return _PRIMARY_MESSAGE + (_SYNC if managed else "") + _PRIMARY_TAIL


def _primary_verb(cmd: ParsedCommand) -> str | None:
    """Return the verb of a git or gh call that changes a checkout's branch, else None."""
    if cmd.name == "gh":
        return "pr create" if opens_pr(cmd) else None
    if cmd.name != "git" or is_read_only_git(cmd):
        return None
    verb = next((word for word in cmd.words if word in _PRIMARY_BLOCKED), None)
    if verb is not None and asks_help(cmd.name, cmd.words, cmd.words.index(verb) + 1):
        return None
    if verb in _FF_ONLY and "--ff-only" in cmd.words:
        return None
    if verb == "stash" and not _STASH_RESTORES & set(cmd.words):
        return None
    if verb is None and cmd.words[:1] == ["branch"] and _forces(cmd.words[1:]):
        return "branch --force"
    return verb


def _stashed_earlier(
    commands: list[ParsedCommand], index: int, roots: list[str]
) -> bool:
    """Whether a `git stash` push in the same directory runs earlier in the shell line."""
    directory = git_directory(commands, index, roots)
    return any(
        cmd.name == "git"
        and _primary_verb(cmd) is None
        and "stash" in cmd.words
        and not {"list", "show", "drop", "clear"} & set(cmd.words)
        and git_directory(commands, earlier, roots) == directory
        for earlier, cmd in enumerate(commands[:index])
    )


def _forces(words: list[str]) -> bool:
    """Whether the options force a branch move: ``--force`` or a short-option group holding ``f``."""
    return any(
        word == "--force" or (word[:1] == "-" and word[1:2] != "-" and "f" in word)
        for word in words
    )


def _reapply_commands(toplevel: Path) -> set[tuple[str, ...]]:
    """Return the git calls of each command llm-prompts printed to reapply what a sync set aside in the checkout."""
    from ..git.main_sync import saved_conflicts  # ruff: ignore[import-outside-top-level]

    commands = {
        (cmd.name, *words)
        for line in saved_conflicts(toplevel)
        for cmd in parse_line(line.partition("reapply them with: ")[2])
        for words in (cmd.words, [word for word in cmd.words if word != "--index"])
    }
    if any(command[:2] == ("git", "rebase") for command in commands):
        commands |= {
            ("git", "rebase", f"--{step}") for step in ("continue", "skip", "abort")
        }
    return commands


def _safe_change(
    verb: str, commands: list[ParsedCommand], index: int, roots: list[str]
) -> bool:
    """Whether a stash, push or reset in a primary checkout keeps its committed work."""
    directory = git_directory(commands, index, roots)
    words = commands[index].words
    if verb == "stash":
        return _stashed_earlier(commands, index, roots)
    if verb == "push":
        return pushes_fast_forwarded_head(words, directory)
    return verb == "reset" and resets_to_landed_upstream(words, directory)


class PrimaryCheckoutGuard(GatePlugin):
    """Blocks a fork's or subagent's changes to a repo's primary checkout, so it works in its worktree."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Block a branch-changing git or gh call in a primary checkout."""
        if hook_name != PluginScope.PRE_SHELL or not (
            kwargs.get("agent_id") or os.environ.get("PI_CONTEXT_CHILD")
        ):
            return None
        roots = cast("list[str]", kwargs.get("workspace_roots") or [])
        commands = parse_line(cast("str", kwargs.get("command") or ""))
        for index, cmd in enumerate(commands):
            if (verb := _primary_verb(cmd)) is None:
                continue
            directory = git_directory(commands, index, roots)
            toplevel = is_primary(directory)
            if toplevel is None or (cmd.name, *cmd.words) in _reapply_commands(
                toplevel
            ):
                continue
            if _safe_change(verb, commands, index, roots):
                continue
            return HookResult(block=_primary_message(toplevel))
        return None
