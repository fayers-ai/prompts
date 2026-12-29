"""Cline-hooks plugin that blocks a git push that loses commits, and a push or gh write that sends a listed name to a public host."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers.commands import is_read_only_git

from .commit.base import _parse, _repo, _root
from .commit.pushing import _push_block, _push_remote
from .gate import GatePlugin, guards_active
from .git_directory import git_directory, subcommand_at
from .push import leak_names, publish

if TYPE_CHECKING:
    import logging

    from cline_hooks.handlers.commands import ParsedCommand


def _is_push(cmd: ParsedCommand) -> bool:
    """Return whether a command is a git push that sends something."""
    return (
        cmd.name == "git"
        and not is_read_only_git(cmd)
        and cmd.words[subcommand_at(cmd.words) :][:1] == ["push"]
    )


class CommitGuard(GatePlugin):
    """Blocks a push of HEAD mid-operation, a push that empties a remote branch, and a public push or gh write that holds a listed name."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Check a shell call before it runs."""
        if hook_name != PluginScope.PRE_SHELL or not guards_active():
            return None
        command = cast("str", kwargs.get("command") or "")
        roots = cast("list[str]", kwargs.get("workspace_roots") or [])
        block = self._block(command, roots)
        return HookResult(block=block) if block else None

    def _block(self, command: str, workspace_roots: list[str]) -> str | None:
        """Return the block of the first command that has one, else None."""
        commands, root = _parse(command, split=True) or [], _root(workspace_roots)
        for index, cmd in enumerate(commands):
            if named := publish.publish_block(command, commands, index, root):
                return named
            if not _is_push(cmd):
                continue
            repo = _repo(git_directory(commands, index, workspace_roots))
            if repo and (
                block := _push_block(repo, cmd.words, command)
                or leak_names.leak_block(repo[0], cmd.words, _push_remote(repo[0]))
            ):
                return block
        return None
