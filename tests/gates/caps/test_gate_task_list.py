"""Tests that task-list text gates on the TASK_LIST capability."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub
from support.frontends.pi_copy import (
    assert_copy_renders_as_pi,
    shared_source as _source,
)

if TYPE_CHECKING:
    from fai_core import Frontend

_HANDOFF = "skills/handoff/SKILL.md"
_AFK = "skills/afk/SKILL.md"
_SESSION_END = "skills/session-end/SKILL.md"
_TEAM_START = "includes/team-start.md"
_WORKER = "agents/worker.md"
_SOURCES = (_HANDOFF, _AFK, _SESSION_END, _TEAM_START, _WORKER)
_TASK_ROLES = (
    ToolRole.TASK_CREATE,
    ToolRole.TASK_GET,
    ToolRole.TASK_LIST,
    ToolRole.TASK_UPDATE,
)
_TASK_LIST_WITH_BUNDLES = ClaudeCode.capabilities | {FrontendCapability.ROLE_BUNDLES}

pytestmark = pytest.mark.real_prompts


def _render(frontend: type[Frontend], relative: str) -> str:
    return render_text(_source(relative), frontend, features_stub())


def test_frontend_copying_pi_renders_pi_text(monkeypatch: pytest.MonkeyPatch) -> None:
    assert_copy_renders_as_pi(monkeypatch, _SOURCES)


def test_handoff_with_a_task_list_tracks_steps_with_the_task_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(
        monkeypatch, ClaudeCode, capabilities=_TASK_LIST_WITH_BUNDLES
    )
    assert "with the harness task tools" in _render(frontend, _HANDOFF)


def test_handoff_without_a_task_list_tracks_steps_in_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task_tools = {role: ClaudeCode.native_tools[role] for role in _TASK_ROLES}
    frontend = new_frontend(
        monkeypatch, Codex, native_tools={**Codex.native_tools, **task_tools}
    )
    assert "as memory `task/` entities" in _render(frontend, _HANDOFF)


def test_session_end_without_a_task_list_names_no_shared_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(new_frontend(monkeypatch, Codex), _SESSION_END)
    assert "Shared agent-team `TaskList` items" not in text


def test_afk_without_a_task_list_blocks_the_memory_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(new_frontend(monkeypatch, Codex), _AFK)
    assert "MUST set the parked work's memory `task/` to `blocked`" in text


def test_team_start_with_a_task_list_names_the_frontends_task_get_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(
        monkeypatch,
        ClaudeCode,
        capabilities=_TASK_LIST_WITH_BUNDLES,
        native_tools={**ClaudeCode.native_tools, ToolRole.TASK_GET: "ReadTask"},
    )
    assert "you MUST `ReadTask` again" in _render(frontend, _TEAM_START)


def test_team_start_without_a_task_list_claims_no_next_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(new_frontend(monkeypatch, Codex), _TEAM_START)
    assert "SHOULD claim the next unowned unblocked task" not in text
