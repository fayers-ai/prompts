"""Cline-hooks plugin that sends PR open and ready calls to `fai-prompts contribute`."""

from __future__ import annotations

import itertools
import json
import os
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any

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
    " unless the first line of its own task is"
    " `GRANT contribute-sync-apply <branch>` and the command has `--only <branch>`."
    " It removes merged branches and worktrees in other repos."
    " Run `fai-prompts contribute sync` without `--apply` for a dry run,"
    " or leave the apply to the lead."
)


def _content_text(message: dict[str, Any]) -> str:
    """Return the joined text of a message's content."""
    content = message.get("content")
    blocks = content if isinstance(content, list) else [content]
    texts = [b.get("text") if isinstance(b, dict) else b for b in blocks]
    return "\n".join(t for t in texts if isinstance(t, str))


def _text(entry: dict[str, Any]) -> str:
    """Return the text of a session entry's user message, else an empty string."""
    message = entry.get("message")
    if entry.get("type") != "message" or not isinstance(message, dict):
        return ""
    if message.get("role") != "user":
        return ""
    return _content_text(message)


def _entries(transcript_path: object) -> list[dict[str, Any]]:
    """Return the pi session entries, else an empty list."""
    if not isinstance(transcript_path, str) or not transcript_path:
        return []
    try:
        lines = Path(transcript_path).read_text(encoding="utf-8").splitlines()
        entries = [json.loads(line) for line in lines if line.strip()]
    except (OSError, ValueError):
        return []
    return entries if all(isinstance(e, dict) for e in entries) else []


def _own_task(transcript_path: object) -> str | None:
    """Return the first user message after the fork's inherited entries, else None."""
    entries = _entries(transcript_path)
    if not entries or entries[0].get("type") != "session":
        return None
    rest = entries[1:]
    fork = entries[0].get("piContextFork")
    inherited = fork.get("inherited") if isinstance(fork, dict) else None
    if inherited is not None:
        ids = [e.get("id") for e in rest]
        if inherited not in ids:
            return None
        rest = rest[ids.index(inherited) + 1 :]
    text = next((text for e in rest if (text := _text(e))), None)
    return None if text is None else _task_of_message(text)


def _claude_task(transcript_path: object, agent_id: object) -> str | None:
    """Return the first user text in a Claude Code subagent's own transcript."""
    if not isinstance(agent_id, str) or not agent_id:
        return None
    if not isinstance(transcript_path, str) or not transcript_path:
        return None
    path = Path(transcript_path)
    folder = (
        path.parent
        if path.parent.name == "subagents"
        else path.with_suffix("") / "subagents"
    )
    for entry in _entries(str(folder / f"agent-{agent_id}.jsonl")):
        message = entry.get("message")
        if entry.get("type") != "user" or not isinstance(message, dict):
            continue
        return _content_text(message) or None
    return None


_PAST_SUMMARY_END = (
    "\n\nYour current task is the one below. Reply with its result only.\n\n"
)
_COLD_SUMMARY_HEAD = "Summary of the session you fork from:\n"
_REF_BLOCK = "\n\nText of ref "


def _task_of_message(message: str) -> str:
    """Return the text after a pi fork message's `Task: ` marker, else the message.

    This follows `taskOfMessage` in forks/seed.ts.
    """
    past_end = message.rfind(_PAST_SUMMARY_END)
    if past_end >= 0:
        start = past_end + len(_PAST_SUMMARY_END)
    elif _COLD_SUMMARY_HEAD in message:
        start = message.rfind("\n\nTask: ") + 2
    else:
        start = 0
    at = message.find("Task: ", start)
    if at < 0:
        return message
    task = message[at + len("Task: ") :]
    return task.split(_REF_BLOCK, 1)[0]


def _task_allows(
    command: ParsedCommand, transcript_path: object, agent_id: object = None
) -> bool:
    """Return whether the delegate's own task starts with the branch's grant token."""
    only = _flag_values(command.words, {"--only"})
    if len(only) != 1 or sum(w.startswith("--only") for w in command.words) != 1:
        return False
    branch = only[0]
    task = _own_task(transcript_path) or _claude_task(transcript_path, agent_id)
    token = f"GRANT contribute-sync-apply {branch}"
    first = ""
    if task is not None:
        first = task.split("\n", 1)[0].rstrip()
    return bool(branch) and first == token


def sync_apply_block(
    command: ParsedCommand, transcript_path: object = None, agent_id: object = None
) -> str | None:
    """Return the block for a `contribute sync --apply` call, else None.

    The first user message after the fork's inherited entries (pi), or the first
    user message in a Claude Code subagent's own transcript, allows the call when
    its first line is exactly `GRANT contribute-sync-apply <branch>`, for the
    `--only` branch.
    """
    args = command.args
    if command.name not in {"fai-prompts", "llm-prompts"}:
        return None
    if args[:2] != ["contribute", "sync"] or "--apply" not in command.words:
        return None
    if _task_allows(command, transcript_path, agent_id):
        return None
    return _SYNC_APPLY_MESSAGE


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
            if delegate and (
                block := sync_apply_block(
                    cmd, kwargs.get("transcript_path"), kwargs.get("agent_id")
                )
            ):
                return merge_results([*results, HookResult(block=block)])
            if block := contribute_block(cmd, cwd):
                return merge_results([*results, HookResult(block=block)])
            undrafted = undraft_result(cmd, cwd)
            if undrafted and readies and not undrafted.block:
                undrafted = None
            results.append(undrafted)
        return merge_results(results)
