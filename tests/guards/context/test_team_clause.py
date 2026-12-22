"""Tests for the agent-team clause added to a context nudge."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from cline_hooks.core.vocabulary import CanonicalTool, PluginScope
from fai_core import ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from support.frontends.features_stub import features_stub
from support.hooks.plugin_fixtures import (  # ruff: ignore[unused-import]
    canonical_state,
)

from llm_prompts.guards.nudges import team_clause
from llm_prompts.guards.nudges.team_clause import with_team_clause
from llm_prompts.guards.nudges.tracking import TrackingPlugin

if TYPE_CHECKING:
    from fai_core import Frontend

pytestmark = pytest.mark.usefixtures("canonical_state")

NOTE = "Context is high."
TASK = "t"
COMPACT_CLAUSE = "Before compacting"
HANDOFF_CLAUSE = "Before handing off"


def _session(
    monkeypatch: pytest.MonkeyPatch,
    like: type[Frontend] = ClaudeCode,
    **overrides: object,
) -> type[Frontend]:
    frontend = new_frontend(monkeypatch, like=like, **overrides)
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", frontend.name)
    return frontend


def _track(tool_name: str, task_id: str = TASK) -> None:
    TrackingPlugin().on_hook(
        PluginScope.TRACK_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id=task_id,
        tool_name=tool_name,
        raw_tool_name=tool_name,
        parameters={},
    )


def test_message_use_adds_the_clause(monkeypatch: pytest.MonkeyPatch) -> None:
    frontend = _session(monkeypatch)
    _track(frontend.native_tools[ToolRole.SEND_MESSAGE])

    result = with_team_clause(NOTE, TASK)

    assert result.startswith(NOTE)
    assert result != NOTE


def test_spawn_use_adds_the_clause(monkeypatch: pytest.MonkeyPatch) -> None:
    _session(monkeypatch)
    _track(CanonicalTool.SPAWN_AGENT)

    result = with_team_clause(NOTE, TASK)

    assert result.startswith(NOTE)
    assert result != NOTE


def test_no_team_use_leaves_the_note(monkeypatch: pytest.MonkeyPatch) -> None:
    _session(monkeypatch)

    assert with_team_clause(NOTE, TASK) == NOTE


def test_renamed_send_message_tool_is_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = {**ClaudeCode.native_tools, ToolRole.SEND_MESSAGE: "RelayNote"}
    _session(monkeypatch, native_tools=tools)
    _track("RelayNote")

    assert with_team_clause(NOTE, TASK) != NOTE


def test_send_message_name_without_the_role_is_not_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch, like=Pi)
    _track("SendMessage")

    assert with_team_clause(NOTE, TASK) == NOTE


def test_compact_now_session_gets_the_compacting_clause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch)
    monkeypatch.setattr(
        team_clause, "runtime_features", lambda _: features_stub(["compact_now"])
    )
    _track(CanonicalTool.SPAWN_AGENT)

    assert COMPACT_CLAUSE in with_team_clause(NOTE, TASK)


def test_session_without_compact_now_gets_the_handoff_clause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch, like=Pi)
    monkeypatch.setattr(team_clause, "runtime_features", lambda _: features_stub())
    _track(CanonicalTool.SPAWN_AGENT)

    assert HANDOFF_CLAUSE in with_team_clause(NOTE, TASK)
