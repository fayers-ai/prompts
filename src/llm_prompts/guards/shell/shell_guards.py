from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import re
from typing import TYPE_CHECKING, cast

from cline_hooks.core.host.git import has_linked_worktrees
from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers.commands import (
    extract_commands,
    gh_post_body_sources,
    is_git_push,
    is_git_stash_write,
    parse_command,
)
from cline_hooks.handlers.guards.herdr_guard import (
    removed_worktree_paths,
    workspace_linking,
)
from cline_hooks.handlers.guards.push_guard import marker_above_repo
from cline_hooks.handlers.search_scope import effective_cwd

from llm_prompts.guards.gate import ShellGuard
from llm_prompts.guards.git_directory import git_directory, subcommand_at

if TYPE_CHECKING:
    import logging

    from cline_hooks.handlers.commands import ParsedCommand

_TRUNCATION_MARKERS = {
    "[more: offset": re.compile(r"^\[more: offset \d+\]$", re.MULTILINE),
    "[capped:": re.compile(
        r"^\[capped: \d+ chars, ref \S+; result_fetch\(", re.MULTILINE
    ),
}


def _read_body_file(path: str, cwd: str) -> str:
    """Return a body file's text, or an empty string for stdin or an unreadable file."""
    if path == "-":
        return ""
    try:
        return (Path(cwd) / path).read_text(errors="replace")
    except OSError:
        return ""


def _truncation_marker(commands: list[ParsedCommand], cwd: str) -> str | None:
    """Return the first truncation marker in a gh post body or body file, else None."""
    bodies: list[str] = []
    for cmd in commands:
        inline, files = gh_post_body_sources(cmd)
        bodies += [*inline, *(_read_body_file(path, cwd) for path in files)]
    return next(
        (
            marker
            for marker, pattern in _TRUNCATION_MARKERS.items()
            for body in bodies
            if pattern.search(body)
        ),
        None,
    )


def _shared_stash(commands: list[ParsedCommand], session_cwd: str) -> bool:
    """Check for a stash-writing `git stash` that runs in a repo with linked worktrees.

    Returns:
        bool: True if such a command is present.
    """
    for index, cmd in enumerate(commands):
        if not is_git_stash_write(
            replace(cmd, words=cmd.words[subcommand_at(cmd.words) :])
        ):
            continue
        directory = effective_cwd(commands, index, session_cwd)
        if "-C" in cmd.words:
            directory = os.path.join(directory, cmd.words[cmd.words.index("-C") + 1])  # ruff: ignore[os-path-join]
        directories = {directory, git_directory(commands, index, [session_cwd])}
        if any(map(has_linked_worktrees, directories)):
            return True
    return False


def _pre_shell_guard(logger: logging.Logger, **kwargs: object) -> HookResult | None:
    """Block a git push, a shared git stash, a worktree removal or a truncated gh post.

    Args:
        logger: This plugin's hook-scoped child logger.
        **kwargs: The PreShell dispatch kwargs (command, workspace_roots).

    Returns:
        A blocking HookResult for a blocked push, a git stash, a linked worktree removal or a truncated gh post,
        or None.
    """
    command = cast("str", kwargs.get("command") or "")
    workspace_roots = cast("list[str]", kwargs.get("workspace_roots") or [])

    import bashlex.errors  # type: ignore[import-untyped]

    try:
        parsed = parse_command(command)
    except (bashlex.errors.ParsingError, NotImplementedError):
        return None
    commands = extract_commands(parsed)

    if is_git_push(commands):
        marker = marker_above_repo(workspace_roots)
        if marker:
            logger.debug("Blocked git push: repo is inside a managed workspace")
            return HookResult(
                block=(
                    f"git push is blocked here: this repository is inside a managed "
                    f"workspace (a '{marker}' entry was found at or above the repo root). "
                    f"MUST use the workspace's own review/submit workflow instead of "
                    f"pushing directly."
                )
            )

    session_cwd = workspace_roots[0] if workspace_roots else os.getcwd()  # ruff: ignore[os-getcwd]
    if _shared_stash(commands, session_cwd):
        logger.debug("Blocked git stash: the repo has linked worktrees")
        return HookResult(
            block=(
                "git stash is blocked: every worktree of the repo shares one stash list. "
                "Make a WIP commit or use git diff > file instead."
            )
        )
    truncation_marker = _truncation_marker(commands, session_cwd)
    if truncation_marker:
        logger.debug("Blocked gh post: its body holds a truncation marker")
        return HookResult(
            block=(
                f"gh post blocked: its body holds the truncation marker `{truncation_marker}`. "
                f"MUST fetch the full text and post that."
            )
        )

    workspace_id = workspace_linking(removed_worktree_paths(commands), session_cwd)
    if workspace_id:
        logger.debug("Blocked git worktree remove: a Herdr workspace links the path")
        return HookResult(
            block=(
                f"git worktree remove is blocked: Herdr workspace {workspace_id} links this worktree path. "
                f"Once no live agent runs there, MUST close it with `herdr workspace close {workspace_id}` "
                f"and then retry."
            )
        )
    return None


class ShellGuardsPlugin(ShellGuard):
    """Bundled plugin enforcing shell-command guards."""

    fails_closed = True
    # Every check only reads state, so each step of a chain can be probed alone.
    names_blocked_step = True

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Dispatch PreShell events to the shell-command guards.

        Args:
            hook_name: The hook or plugin-scope name.
            logger: This plugin's hook-scoped child logger.
            **kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult with a block reason or notes, or None.
        """
        if hook_name == PluginScope.PRE_SHELL:
            return _pre_shell_guard(logger, **kwargs)
        return None
