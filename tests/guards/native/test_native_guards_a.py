"""Tests that four guards read their frontend facts from fai-core."""

from __future__ import annotations

import ast
import json
import logging
from pathlib import Path

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.protocol import set_protocol
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool, PluginScope
from cline_hooks.frontends.pi.protocol import PiProtocol
from fai_core import FrontendCapability
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from support.frontends.features_stub import features_stub

from llm_prompts.guards.delegation.bash_timeout import (
    DEFAULT_BASH_TIMEOUT_SECONDS,
    BashTimeoutPlugin,
)
from llm_prompts.guards.delegation.fork_watch import ForkWatchPlugin
from llm_prompts.guards.worktree import agent_worktree, checkout_lock
from llm_prompts.guards.worktree.agent_worktree import AgentWorktreePlugin

LOGGER = logging.getLogger("test")
WRITER_WORKTREES = "writer-worktrees"
FORK_WATCH = "fai-prompts watch pr 1 --timeout 3600"
GUARD_MODULES = (
    "delegation/bash_timeout.py",
    "delegation/fork_watch.py",
    "worktree/agent_worktree.py",
    "worktree/checkout_lock.py",
)
FRONTEND_NAMES = {"Pi", "PiProtocol", "ClaudeCodeProtocol"}


def _session(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(FRONTEND_ENV_KEY, name)
    set_protocol(PiProtocol())


def _shell_call(command: dict[str, object]) -> object:
    return BashTimeoutPlugin().on_hook(
        CanonicalHook.PRE_TOOL_USE,
        logger=LOGGER,
        task_id="t",
        tool_name=CanonicalTool.SHELL,
        parameters=command,
        tool_input=command,
        workspace_roots=[],
    )


def test_a_shell_call_without_a_timeout_gets_the_default_where_the_frontend_has_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert FrontendCapability.SHELL_NO_DEFAULT_TIMEOUT in Pi.capabilities
    _session(monkeypatch, Pi.name)

    result = _shell_call({"command": "ls"})

    assert result is not None
    assert result.updated_input == {  # type: ignore[attr-defined]
        "command": "ls",
        "timeout": DEFAULT_BASH_TIMEOUT_SECONDS,
    }


@pytest.mark.parametrize("like", [ClaudeCode, Pi], ids=[ClaudeCode.name, "pi-copy"])
def test_a_shell_call_is_unchanged_where_the_frontend_has_its_own_default_timeout(
    monkeypatch: pytest.MonkeyPatch, like: type[Pi | ClaudeCode]
) -> None:
    frontend = new_frontend(
        monkeypatch,
        like=like,
        capabilities=like.capabilities - {FrontendCapability.SHELL_NO_DEFAULT_TIMEOUT},
    )
    _session(monkeypatch, frontend.name)

    assert _shell_call({"command": "ls"}) is None


def _fork_watch(command: str) -> object:
    return ForkWatchPlugin().on_hook(
        PluginScope.PRE_SHELL,
        logger=LOGGER,
        task_id="t",
        tool_name=CanonicalTool.SHELL,
        command=command,
        parameters={"command": command},
        workspace_roots=[],
        agent_id="fork-1",
    )


def test_a_forks_long_watch_is_blocked_where_the_frontend_has_no_default_shell_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch, Pi.name)

    result = _fork_watch(FORK_WATCH)

    assert result is not None
    assert result.block  # type: ignore[attr-defined]


def test_a_forks_long_watch_is_allowed_where_the_frontend_has_a_default_shell_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(
        monkeypatch,
        capabilities=Pi.capabilities - {FrontendCapability.SHELL_NO_DEFAULT_TIMEOUT},
    )
    _session(monkeypatch, frontend.name)

    assert _fork_watch(FORK_WATCH) is None


def _writer_edit(monkeypatch: pytest.MonkeyPatch, features: object) -> object:
    monkeypatch.setattr(
        "llm_prompts.render.core.features.runtime_features", lambda _frontend: features
    )
    monkeypatch.setattr(
        agent_worktree, "_worktree_path", lambda path, worktree: Path("/wt/a.py")
    )
    tool_input = {"path": "/primary/a.py", "edits": []}
    return AgentWorktreePlugin().on_hook(
        CanonicalHook.PRE_TOOL_USE,
        logger=LOGGER,
        task_id="t",
        tool_name=CanonicalTool.EDIT,
        parameters=tool_input,
        tool_input=tool_input,
        workspace_roots=["/wt"],
        agent_type=agent_worktree.WRITER_ROLE,
        agent_id="w1",
    )


def test_a_writers_edit_moves_into_its_worktree_where_features_hold_writer_worktrees(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch, Pi.name)

    result = _writer_edit(monkeypatch, features_stub(features=[WRITER_WORKTREES]))

    assert result is not None
    assert result.updated_input["path"] == "/wt/a.py"  # type: ignore[attr-defined]


def test_a_writers_edit_is_unchanged_where_the_runtime_features_lack_writer_worktrees(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(monkeypatch)
    _session(monkeypatch, frontend.name)

    assert _writer_edit(monkeypatch, features_stub()) is None


def _locked_pid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, frontend: str
) -> int | None:
    _session(monkeypatch, frontend)
    monkeypatch.setattr(
        checkout_lock, "_git_dir_of", lambda path: str(tmp_path / ".git")
    )
    monkeypatch.setattr(checkout_lock, "agent_pid", lambda: 4242)

    checkout_lock._claim([([str(tmp_path / "a.txt")], False)], "s1", take=True)

    (lock,) = json.loads(checkout_lock._locks_path().read_text())
    pid: int | None = lock["pid"]
    return pid


def test_a_checkout_lock_records_the_agent_pid_where_the_frontend_has_tool_call_guards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert FrontendCapability.TOOL_CALL_GUARDS in ClaudeCode.capabilities

    assert _locked_pid(monkeypatch, tmp_path, ClaudeCode.name) == 4242


def test_a_checkout_lock_records_no_pid_where_the_frontend_lacks_tool_call_guards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frontend = new_frontend(
        monkeypatch,
        like=ClaudeCode,
        capabilities=ClaudeCode.capabilities - {FrontendCapability.TOOL_CALL_GUARDS},
    )

    assert _locked_pid(monkeypatch, tmp_path, frontend.name) is None


def test_the_four_guard_modules_import_no_frontend_protocol_or_definition() -> None:
    guards = Path(checkout_lock.__file__).parent.parent
    imported = {
        alias.name
        for module in GUARD_MODULES
        for node in ast.walk(ast.parse((guards / module).read_text()))
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }

    assert not imported & FRONTEND_NAMES
