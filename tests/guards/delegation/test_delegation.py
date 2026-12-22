from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import CanonicalHook, PluginScope
from cline_hooks.state.track.agents import record_agent_use
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
import pytest

from llm_prompts.guards.delegation.delegation import DelegationPlugin

UNSUPPORTED_SYNTAX = ["ls $((1+2))", "case x in a) ls;; esac", "ls a'${b' x}"]

if TYPE_CHECKING:
    from _pytest.monkeypatch import MonkeyPatch

_TASK = "task-1"
_ENABLED_ENV = {FRONTEND_ENV_KEY: ClaudeCode.name, ClaudeCode.task_list_env: "1"}


def _enable(monkeypatch: MonkeyPatch) -> None:
    for key in list(os.environ):
        monkeypatch.delenv(key)
    for key, value in _ENABLED_ENV.items():
        monkeypatch.setenv(key, value)


def _disable(monkeypatch: MonkeyPatch) -> None:
    for key in list(os.environ):
        monkeypatch.delenv(key)


def _pre_tool_use(
    tool_name: str, *, agent_type: str = "", agent_id: str | None = None
) -> dict[str, object]:
    return {
        "task_id": _TASK,
        "tool_name": tool_name,
        "parameters": {},
        "workspace_roots": [],
        "agent_type": agent_type,
        "agent_id": agent_id,
    }


def _pre_shell(
    command: str, *, agent_type: str = "", agent_id: str | None = None
) -> dict[str, object]:
    return {
        "task_id": _TASK,
        "tool_name": "execute_command",
        "command": command,
        "workspace_roots": [],
        "agent_type": agent_type,
        "agent_id": agent_id,
    }


class TestNudgeWording:
    def test_requires_delegating_real_work_and_allows_a_small_fix_inline(
        self, monkeypatch: MonkeyPatch
    ) -> None:
        _enable(monkeypatch)
        result = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            **_pre_tool_use("replace_in_file"),
        )
        assert isinstance(result, HookResult)
        note = result.notes[0]
        assert "MUST delegate" in note
        assert "small fix" in note
        assert "MAY run inline" in note


class TestFileEditTools:
    def test_fires_on_edit(self, monkeypatch: MonkeyPatch) -> None:
        _enable(monkeypatch)
        result = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            **_pre_tool_use("replace_in_file"),
        )
        assert isinstance(result, HookResult)
        assert result.notes

    def test_fires_on_write(self, monkeypatch: MonkeyPatch) -> None:
        _enable(monkeypatch)
        result = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            **_pre_tool_use("write_to_file"),
        )
        assert isinstance(result, HookResult)
        assert result.notes

    def test_silent_when_env_var_unset(self, monkeypatch: MonkeyPatch) -> None:
        _disable(monkeypatch)
        result = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            **_pre_tool_use("replace_in_file"),
        )
        assert result is None

    def test_silent_for_subagent(self, monkeypatch: MonkeyPatch) -> None:
        _enable(monkeypatch)
        result = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            **_pre_tool_use("replace_in_file", agent_type="Explore", agent_id="sub-1"),
        )
        assert result is None

    def test_silent_for_teammate(self, monkeypatch: MonkeyPatch) -> None:
        _enable(monkeypatch)
        result = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            is_teammate=True,
            **_pre_tool_use("replace_in_file"),
        )
        assert result is None

    def test_fires_for_top_level_main_agent(self, monkeypatch: MonkeyPatch) -> None:
        _enable(monkeypatch)
        result = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            **_pre_tool_use("replace_in_file", agent_type="main"),
        )
        assert isinstance(result, HookResult)
        assert result.notes

    def test_silent_after_agent_recorded(self, monkeypatch: MonkeyPatch) -> None:
        _enable(monkeypatch)
        record_agent_use(_TASK, "Agent")
        result = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            **_pre_tool_use("replace_in_file"),
        )
        assert result is None

    def test_fires_only_once_per_session(self, monkeypatch: MonkeyPatch) -> None:
        _enable(monkeypatch)
        first = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            **_pre_tool_use("replace_in_file"),
        )
        second = DelegationPlugin().on_hook(
            CanonicalHook.PRE_TOOL_USE,
            logger=logging.getLogger("test"),
            **_pre_tool_use("write_to_file"),
        )
        assert first is not None
        assert first.notes
        assert second is None


class TestShellCommands:
    @pytest.mark.parametrize(
        "command",
        ["ls -la", "git status", "rg foo", "ls && git log", ""],
    )
    def test_silent_for_read_only_or_empty_command(
        self, monkeypatch: MonkeyPatch, command: str
    ) -> None:
        _enable(monkeypatch)
        result = DelegationPlugin().on_hook(
            PluginScope.PRE_SHELL,
            logger=logging.getLogger("test"),
            **_pre_shell(command),
        )
        assert result is None

    @pytest.mark.parametrize("command", UNSUPPORTED_SYNTAX)
    def test_silent_for_command_bashlex_cannot_parse(
        self, monkeypatch: MonkeyPatch, command: str
    ) -> None:
        _enable(monkeypatch)
        result = DelegationPlugin().on_hook(
            PluginScope.PRE_SHELL,
            logger=logging.getLogger("test"),
            **_pre_shell(command),
        )
        assert result is None

    @pytest.mark.parametrize(
        "command",
        [
            "pytest",
            "npm run build",
            "sed -i s/a/b/ f",
            "echo x > f",
            "git commit -m x",
            "ls && rm y",
        ],
    )
    def test_fires_for_mutating_command(
        self, monkeypatch: MonkeyPatch, command: str
    ) -> None:
        _enable(monkeypatch)
        result = DelegationPlugin().on_hook(
            PluginScope.PRE_SHELL,
            logger=logging.getLogger("test"),
            **_pre_shell(command),
        )
        assert isinstance(result, HookResult)
        assert result.notes
