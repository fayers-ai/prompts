from __future__ import annotations

import os
from pathlib import Path
import shlex
import time
from typing import TYPE_CHECKING

from cline_hooks.core.hook.hook_kwargs import PreShellKwargs, PreToolUseKwargs
from cline_hooks.core.host.install import binary_names
from cline_hooks.core.parameters import FileEditParameters, parameters_for
from cline_hooks.core.plugin import HookResult, HooksPlugin
from cline_hooks.core.protocol import get_protocol
from cline_hooks.core.shared.checkout_locks import (
    _TREE,
    _git_dir_of as _git_dir_of,
    _Lock,
    _locks_path as _locks_path,
    release as release,
)
from cline_hooks.core.vocabulary import (
    FILE_EDIT_TOOLS,
    CanonicalHook,
    CanonicalTool,
    PluginScope,
)
from cline_hooks.handlers.commands import (
    extract_commands,
    is_read_only_git,
    parse_command,
    resolve_target,
    written_paths,
)
from cline_hooks.handlers.search_scope import effective_cwd
from cline_hooks.server import agent_pid
from cline_hooks.state.files.jsonfile import read_json, updated_json
from fai_core import FrontendCapability

from llm_prompts import frontends
from llm_prompts.guards.gate import session_frontend

if TYPE_CHECKING:
    import logging

LOCK_TTL_SECONDS = 5 * 60
UNLOCK_COMMAND = "cline-hook unlock"
TREE_NEUTRAL_GIT = frozenset(
    {"push", "fetch", "worktree", "remote", "config", "clone", "init"}
)


_clock = time.time


def _base(workspace_roots: list[str]) -> str:
    return workspace_roots[0] if workspace_roots else os.getcwd()  # ruff: ignore[os-getcwd]


def _alive(lock: _Lock, now: float) -> bool:
    try:
        os.kill(lock["pid"] or os.getpid(), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return now - lock["at"] < LOCK_TTL_SECONDS


def _claim(
    claims: list[tuple[list[str | None], bool]], session: str, *, take: bool
) -> str | None:
    """Return a block message if another session holds a conflicting lock, else take the session's locks.

    The check and every lock taken share one state transaction, so a conflict adds no lock.
    With `take` False, only check for a conflict and leave every lock as it is.
    """
    now = _clock()
    frontend = frontends.load().get(session_frontend())
    pid = (
        agent_pid()
        if frontend is not None and frontend.has(FrontendCapability.TOOL_CALL_GUARDS)
        else None
    )
    targets = [
        (path, git_dir, _TREE if tree else str(Path(path).resolve()))
        for paths, tree in claims
        for path in paths
        if path is not None
        and (git_dir := _git_dir_of(path)) is not None
        and not (tree and not Path(path).is_dir())
    ]
    if not targets:
        return None
    if not take:
        return _conflict(read_json(_locks_path(), list[_Lock]()), targets, session, now)
    with updated_json(_locks_path(), list[_Lock]()) as locks:
        locks[:] = [lock for lock in locks if _alive(lock, now)]
        if message := _conflict(locks, targets, session, now):
            return message
        mine = {(session, git_dir, name) for _, git_dir, name in targets}
        locks[:] = [
            lock
            for lock in locks
            if (lock["session"], lock["git_dir"], lock["name"]) not in mine
        ]
        locks.extend(
            {
                "git_dir": git_dir,
                "name": name,
                "session": session,
                "at": now,
                "pid": pid,
            }
            for git_dir, name in dict.fromkeys(
                (git_dir, name) for _, git_dir, name in targets
            )
        )
    return None


def _conflict(
    locks: list[_Lock],
    targets: list[tuple[str, str, str]],
    session: str,
    now: float,
) -> str | None:
    for path, git_dir, name in targets:
        holder = next(
            (
                lock
                for lock in locks
                if _conflicts(lock, git_dir, name, session) and _alive(lock, now)
            ),
            None,
        )
        if holder is not None:
            minutes_left = max(1, int((LOCK_TTL_SECONDS - (now - holder["at"])) // 60))
            return (
                f"Cannot change {path}: {holder['name'] or 'the checkout'} is locked by session {holder['session']}, "
                f"free in {minutes_left} min. MUST create your own worktree (`git worktree add <path> -b <branch>`) "
                f"and work there. Run `{UNLOCK_COMMAND} [path]` when you are done with a file."
            )
    return None


def _conflicts(lock: _Lock, git_dir: str, name: str, session: str) -> bool:
    same_name = lock["name"] == name or _TREE in {lock["name"], name}
    return lock["git_dir"] == git_dir and lock["session"] != session and same_name


def _git_target(words: list[str], base: str) -> tuple[str | None, str | None]:
    directory: str | None = base
    remaining = iter(words)
    for word in remaining:
        if word == "-C":
            directory = directory and resolve_target(next(remaining, ""), directory)
        elif word == "-c":
            next(remaining, None)
        elif not word.startswith("-"):
            return word, directory
    return None, directory


def _pre_tool_use(kwargs: PreToolUseKwargs, *, take: bool) -> HookResult | None:
    if kwargs.tool_name not in FILE_EDIT_TOOLS:
        return None
    params = parameters_for(kwargs.tool_name, kwargs.parameters)
    edited = params.all_paths if isinstance(params, FileEditParameters) else []
    base = _base(kwargs.workspace_roots)
    claims: list[tuple[list[str | None], bool]] = [
        ([resolve_target(path, base) for path in edited], False)
    ]
    message = _claim(claims, kwargs.task_id, take=take)
    return HookResult(block=message) if message else None


def _pre_shell(kwargs: PreShellKwargs, *, take: bool) -> HookResult | None:
    import bashlex.errors  # type: ignore[import-untyped]

    try:
        commands = extract_commands(parse_command(kwargs.command))
    except (bashlex.errors.ParsingError, NotImplementedError):
        return None
    claims: list[tuple[list[str | None], bool]] = []
    rewrite: HookResult | None = None
    for index, command in enumerate(commands):
        base = effective_cwd(commands, index, _base(kwargs.workspace_roots))
        if command.name in binary_names() and command.args[:1] == ["unlock"]:
            if "--session" not in command.words:
                flagged = f"{UNLOCK_COMMAND} --session {shlex.quote(kwargs.task_id)}"
                rewrite = HookResult(
                    updated_input={
                        **kwargs.parameters,
                        "command": kwargs.command.replace(UNLOCK_COMMAND, flagged, 1),
                    },
                    fallback_notes=[
                        f"MUST run `{flagged} [path]` so the unlock names your session."
                    ],
                )
            break
        claims.append((written_paths(command, base), False))
        if command.name == "git" and not is_read_only_git(command):
            subcommand, directory = _git_target(command.words, base)
            if subcommand is not None and subcommand not in TREE_NEUTRAL_GIT:
                claims.append(([directory], True))
    if message := _claim(claims, kwargs.task_id, take=take):
        return HookResult(block=message)
    return None if take else rewrite


class CheckoutLockPlugin(HooksPlugin):
    """Bundled plugin giving each file and git working tree a single editing session."""

    fails_closed = True
    runs_last = True

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Return a block for an edit or git command on another session's lock, and release locks as sessions end."""
        if hook_name == CanonicalHook.PRE_TOOL_USE:
            return _pre_tool_use(PreToolUseKwargs.build(kwargs), take=False)
        if hook_name == PluginScope.PRE_SHELL:
            return _pre_shell(PreShellKwargs.build(kwargs), take=False)
        if hook_name == PluginScope.TOOL_ACCEPTED:
            accepted = PreToolUseKwargs.build(kwargs)
            if accepted.tool_name in FILE_EDIT_TOOLS:
                return _pre_tool_use(accepted, take=True)
            if accepted.tool_name == CanonicalTool.SHELL:
                command = accepted.parameters.get("command", "")
                return _pre_shell(
                    PreShellKwargs.build({**kwargs, "command": command}), take=True
                )
            return None
        ends_turn = hook_name == CanonicalHook.AGENT_IDLE or (
            hook_name == CanonicalHook.STOP
            and CanonicalHook.AGENT_IDLE not in get_protocol().supported_hooks
        )
        if ends_turn or hook_name in {
            CanonicalHook.SUBAGENT_STOP,
            CanonicalHook.SESSION_END,
        }:
            release(str(kwargs.get("task_id") or ""), idle=ends_turn)
        return None
