"""Cline-hooks plugin that sends PR open and ready calls to `fai-prompts contribute`."""

from __future__ import annotations

import itertools
import os
from pathlib import Path
import re
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult

from llm_prompts.guards.gate import GatePlugin
from llm_prompts.guards.pr.undraft import merge_results, undraft_result
from llm_prompts.guards.review_limit import pre_shell_commands
from llm_prompts.tools.repos import OWNER

if TYPE_CHECKING:
    import logging

    from cline_hooks.handlers.commands import ParsedCommand

_PR_OPEN_PATH = re.compile(r"/?repos/([^/]+)/([^/]+)/pulls/?(\?.*)?$")
_PR_PATH = re.compile(r"/?repos/([^/]+)/([^/]+)/pulls/\d+/?$")
_UNDRAFT_FIELD = re.compile(r"^draft=false$", re.IGNORECASE)
_METHOD_FLAGS = {"-X", "--method"}
_FIELD_FLAGS = {"-f", "-F", "--field", "--raw-field", "--input"}


def _flag_values(words: list[str], flags: set[str]) -> list[str]:
    """Return the values passed to the flags as `--flag value` or `--flag=value`."""
    return [value for flag, value in itertools.pairwise(words) if flag in flags] + [
        word.partition("=")[2]
        for word in words
        if word.partition("=")[0] in flags and "=" in word
    ]


def _creates_pr_through_api(words: list[str]) -> str | None:
    """Return the `owner/name` a `gh api` call posts a new PR to, else None."""
    paths = [m for word in words if (m := _PR_OPEN_PATH.match(word))]
    methods = [method.upper() for method in _flag_values(words, _METHOD_FLAGS)]
    posts = "POST" in methods or (
        not methods and any(word in _FIELD_FLAGS for word in words)
    )
    return f"{paths[0][1]}/{paths[0][2]}" if paths and posts else None


def _readies_pr_through_api(words: list[str]) -> str | None:
    """Return the `owner/name` a `gh api` call patches to `draft=false`, else None."""
    paths = [m for word in words if (m := _PR_PATH.match(word))]
    patches = "PATCH" in [m.upper() for m in _flag_values(words, _METHOD_FLAGS)]
    fields = _flag_values(words, _FIELD_FLAGS - {"--input"})
    undrafts = any(_UNDRAFT_FIELD.match(field) for field in fields)
    return f"{paths[0][1]}/{paths[0][2]}" if paths and patches and undrafts else None


def _repo_of(command: ParsedCommand, cwd: str) -> str | None:
    """Return the `owner/name` the command targets, from `--repo` or the remotes."""
    from llm_prompts.common.exit_reason import ExitReason
    from llm_prompts.github.api import base_repo

    if named := _flag_values(command.words, {"-R", "--repo"}):
        return "/".join(named[0].split("/")[-2:])
    try:
        return "/".join(base_repo(Path(cwd)))
    except ExitReason:
        return None


def _action(command: ParsedCommand) -> tuple[str, str | None] | None:
    """Return the `contribute` subcommand for the call and any API repo, else None."""
    args, words = command.args, command.words
    if args[:1] == ["api"]:
        if repo := _creates_pr_through_api(words):
            return "open", repo
        repo = _readies_pr_through_api(words)
        return ("ready", repo) if repo else None
    if args[:2] == ["pr", "create"]:
        return "open", None
    if (args[:2] == ["pr", "ready"] and "--undo" not in words) or (
        args[:2] == ["pr", "merge"] and "--auto" in words
    ):
        return "ready", None
    return None


def contribute_command(action: str, repo: str, number: str = "<number>") -> str:
    """Return the `contribute` command for ``action`` on a PR in ``repo``."""
    return f"fai-prompts contribute {action} --repo {repo}" + (
        f" --tier <tier> {number}" if action == "ready" else ""
    )


def contribute_block(command: ParsedCommand, cwd: str) -> str | None:
    """Return the block for a `gh` call that opens or readies a registered repo PR."""
    if command.name != "gh" or not (found := _action(command)):
        return None
    action, repo = found
    from llm_prompts.guards.pr.draft import in_managed_repo

    api_repo = repo
    repo = repo or _repo_of(command, cwd)
    owned = (repo or "").partition("/")[0] == OWNER
    from_fork = (
        not owned
        and action == "ready"
        and not api_repo
        and not _flag_values(command.words, {"-R", "--repo"})
        and in_managed_repo(command.words, Path(cwd))
    )
    if not owned and not from_fork:
        return None
    repo = repo or "<owner>/<repo>"
    use = contribute_command(action, str(repo))
    return (
        f"MUST NOT use `gh` to {action} a PR in {repo}. MUST run `{use}`,"
        " which follows the PR template and the repo's checks."
    )


_SYNC_APPLY_MESSAGE = (
    "A delegate MUST NOT run `fai-prompts contribute sync --apply`"
    " unless its task says so."
    " It removes merged branches and worktrees in other repos."
    " Run `fai-prompts contribute sync` without `--apply` for a dry run,"
    " or leave the apply to the lead."
)


def sync_apply_block(command: ParsedCommand) -> str | None:
    """Return the block for a `contribute sync --apply` call, else None."""
    args = command.args
    if command.name not in {"fai-prompts", "llm-prompts"}:
        return None
    if args[:2] != ["contribute", "sync"]:
        return None
    return _SYNC_APPLY_MESSAGE if "--apply" in command.words else None


def _is_contribute_ready(command: ParsedCommand) -> bool:
    """Return whether ``command`` is `fai-prompts contribute ready`."""
    return command.name in {"fai-prompts", "llm-prompts"} and command.args[:2] == [
        "contribute",
        "ready",
    ]


class ContributeGuard(GatePlugin):
    """Blocks `gh pr create`, `gh pr ready` and `gh pr merge --auto` in those repos."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Return a block for a `gh` PR open or ready call on PreShell."""
        results: list[HookResult | None] = []
        delegate = bool(kwargs.get("agent_id") or os.environ.get("PI_CONTEXT_CHILD"))
        commands = list(pre_shell_commands(hook_name, kwargs))
        readies = any(_is_contribute_ready(cmd) for cmd, _ in commands)
        for cmd, cwd in commands:
            if delegate and (block := sync_apply_block(cmd)):
                return merge_results([*results, HookResult(block=block)])
            if block := contribute_block(cmd, cwd):
                return merge_results([*results, HookResult(block=block)])
            undrafted = undraft_result(cmd, cwd)
            if undrafted and readies and not undrafted.block:
                undrafted = None
            results.append(undrafted)
        return merge_results(results)
