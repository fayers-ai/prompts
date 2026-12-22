"""The context and plan notes follow the session frontend's fai tools and features."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool, PluginScope
from fai_core import ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from support.frontends.features_stub import features_stub
from support.hooks.plugin_fixtures import (  # ruff: ignore[unused-import]
    canonical_state,
)

from llm_prompts.guards.nudges.tracking import TrackingPlugin
from llm_prompts.guards.session import context_usage
from llm_prompts.guards.session.context_usage import (
    CONTEXT_DEGRADED_THRESHOLD,
    CONTEXT_REDUCED_THRESHOLD,
    ContextUsagePlugin,
    context_note,
)
from llm_prompts.guards.session.plan_handoff import (
    PlanHandoffPlugin,
    record_plan_exit,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fai_core import Frontend

pytestmark = pytest.mark.usefixtures("canonical_state")

LOGGER = logging.getLogger("test")
TASK = "context-gates"
COMPACT_TOOL = "compact_now"
REWIND = "checkpoint rewind"


def _session(
    monkeypatch: pytest.MonkeyPatch,
    like: type[Frontend],
    *,
    tools: Iterable[str] = (),
    features: Iterable[str] = (),
    **overrides: object,
) -> type[Frontend]:
    """Make a copy of ``like`` the session frontend with these tools and features."""
    copy = new_frontend(monkeypatch, like=like, **overrides)
    monkeypatch.setenv(FRONTEND_ENV_KEY, copy.name)
    stub = features_stub(tools=tools, features=features)
    monkeypatch.setattr(
        "llm_prompts.render.core.features.build_features", lambda *_a, **_k: stub
    )
    return copy


def _start_team() -> None:
    TrackingPlugin().on_hook(
        PluginScope.TRACK_TOOL_USE,
        logger=LOGGER,
        task_id=TASK,
        tool_name=CanonicalTool.SPAWN_AGENT,
        raw_tool_name=CanonicalTool.SPAWN_AGENT,
        parameters={},
    )


def _long_session_note(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Return the ``[session]`` notes of a main tool call past the session limit."""
    monkeypatch.setattr(context_usage, "_session_limits", lambda: (1, 120))
    result = ContextUsagePlugin().on_hook(
        CanonicalHook.POST_TOOL_USE, logger=LOGGER, task_id=TASK
    )
    notes = result.notes if result else []
    return [note for note in notes if note.startswith("[session]")]


def test_the_reduced_note_names_compact_now_where_the_session_has_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch, ClaudeCode, tools=[COMPACT_TOOL])
    _start_team()

    note = context_note(TASK, CONTEXT_REDUCED_THRESHOLD)

    assert note is not None
    assert COMPACT_TOOL in note
    assert "Before compacting" in note


def test_the_reduced_note_hands_off_where_the_session_has_no_compact_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch, Pi)

    note = context_note(TASK, CONTEXT_REDUCED_THRESHOLD)

    assert note is not None
    assert COMPACT_TOOL not in note
    assert "ask the user" in note


@pytest.mark.parametrize(
    ("features", "rewinds"),
    [(("checkpoint-rewind",), True), ((), False)],
    ids=["checkpoint-rewind", "no-rewind"],
)
def test_the_severe_note_names_a_rewind_only_where_the_session_can_rewind(
    monkeypatch: pytest.MonkeyPatch, features: tuple[str, ...], rewinds: bool
) -> None:
    _session(monkeypatch, ClaudeCode, features=features)

    note = context_note(TASK, CONTEXT_DEGRADED_THRESHOLD)

    assert note is not None
    assert (REWIND in note) is rewinds
    assert ("hand off" in note) is not rewinds


@pytest.mark.parametrize(
    ("tools", "compacts"),
    [((COMPACT_TOOL,), True), ((), False)],
    ids=["compact-now", "no-compact-now"],
)
def test_the_plan_complete_nudge_names_compact_now_only_where_the_session_has_it(
    monkeypatch: pytest.MonkeyPatch, tools: tuple[str, ...], compacts: bool
) -> None:
    _session(monkeypatch, ClaudeCode, tools=tools)
    record_plan_exit(TASK)

    result = PlanHandoffPlugin().on_hook(
        CanonicalHook.USER_PROMPT_SUBMIT, logger=LOGGER, task_id=TASK
    )

    assert result is not None
    note = "".join(result.notes)
    assert (COMPACT_TOOL in note) is compacts
    assert ("hand off" in note) is not compacts


def test_no_session_note_where_the_plugin_sends_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _session(monkeypatch, ClaudeCode, features=["compact-note"])

    assert _long_session_note(monkeypatch) == []


def test_the_session_note_names_the_native_spawn_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = _session(monkeypatch, ClaudeCode)

    [note] = _long_session_note(monkeypatch)

    assert copy.native_tools[ToolRole.SPAWN_AGENT] in note
    assert "subagents" not in note


def test_the_session_note_drops_the_delegate_clause_with_no_way_to_delegate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = {
        role: name
        for role, name in Pi.native_tools.items()
        if role is not ToolRole.SPAWN_AGENT
    }
    _session(monkeypatch, Pi, native_tools=tools)

    [note] = _long_session_note(monkeypatch)

    assert "push more work" not in note
    assert note.endswith("at the next task boundary.")
