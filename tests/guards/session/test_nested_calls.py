from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import CanonicalHook
from cline_hooks.state.track.memory import record_mcp_call
from cline_hooks.state.track.retrospective import get_count, record_session
from cline_hooks.state.track.workspace import record_workspace
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
import pytest
from support.hooks.plugin_fixtures import canonical_state, mocker, stub_transcript  # ruff: ignore[unused-import]

from llm_prompts.guards.build.tools import BuildToolsPlugin
from llm_prompts.guards.delegation.delegation import DelegationPlugin
from llm_prompts.guards.delegation.handback_rescue import HandbackRescuePlugin
from llm_prompts.guards.nudges.nudges import NudgesPlugin
from llm_prompts.guards.nudges.persistence import PersistencePlugin
from llm_prompts.guards.nudges.signals import _RETRO_THRESHOLD
from llm_prompts.guards.nudges.turns import _store, mark_edited
from llm_prompts.guards.session.ecosystem import EcosystemPlugin

pytestmark = pytest.mark.usefixtures("canonical_state")

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pytest_mock import MockerFixture
    from support.hooks.plugin_fixtures import StubTranscript


def test_nested_call_gets_no_workspace_note(tmp_path: Path) -> None:
    record_workspace("t", ["/old"])
    (tmp_path / "pyproject.toml").write_text("")
    result = EcosystemPlugin().on_hook(
        CanonicalHook.POST_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id="t",
        workspace_roots=[str(tmp_path)],
        parent_tool_call_id="outer",
    )
    assert result is None


def test_nested_build_failure_keeps_the_alert() -> None:
    result = BuildToolsPlugin().on_hook(
        CanonicalHook.POST_TOOL_USE,
        logger=logging.getLogger("test"),
        tool_name="execute_command",
        parameters={"command": "just"},
        tool_result="BUILD FAILED",
        parent_tool_call_id="outer",
    )
    assert isinstance(result, HookResult)


def test_nested_edit_marks_the_session_edited_and_keeps_the_commit_reminder(
    mocker: MockerFixture,
) -> None:
    mocker.patch(
        "llm_prompts.guards.nudges.nudges._get_diff_line_count", return_value=500
    )
    result = NudgesPlugin().on_hook(
        CanonicalHook.POST_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id="t",
        tool_name="replace_in_file",
        parameters={},
        workspace_roots=["/ws"],
        parent_tool_call_id="outer",
    )
    assert isinstance(result, HookResult)
    assert "500 lines changed" in result.notes[0]
    assert _store.get("t").edited


def test_nested_wrap_up_skill_counts_the_session_and_keeps_the_retrospective_reminder() -> (
    None
):
    for i in range(_RETRO_THRESHOLD - 1):
        record_session(f"seed-{i}")
    result = NudgesPlugin().on_hook(
        CanonicalHook.POST_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id="t",
        tool_name="use_skill",
        parameters={"skill": "session-end"},
        parent_tool_call_id="outer",
    )
    assert isinstance(result, HookResult)
    assert "/retrospective" in result.notes[0]
    assert get_count() == _RETRO_THRESHOLD


def test_nested_session_end_keeps_the_memory_warning() -> None:
    mark_edited("t")
    record_mcp_call("t", "memory", "read_graph")
    result = PersistencePlugin().on_hook(
        CanonicalHook.POST_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id="t",
        tool_name="use_skill",
        parameters={"skill": "session-end"},
        parent_tool_call_id="outer",
    )
    assert isinstance(result, HookResult)
    assert "memory" in result.notes[0]


def test_nested_edit_keeps_the_delegation_nudge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS", "1")
    monkeypatch.setenv(FRONTEND_ENV_KEY, ClaudeCode.name)
    result = DelegationPlugin().on_hook(
        CanonicalHook.PRE_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id="t",
        tool_name="replace_in_file",
        parameters={},
        workspace_roots=[],
        parent_tool_call_id="outer",
    )
    assert isinstance(result, HookResult)
    assert "delegat" in result.notes[0].lower()


def test_nested_call_keeps_the_rescued_report(
    stub_transcript: Callable[..., StubTranscript],
) -> None:
    stub_transcript(subagent_report_text="the report")
    result = HandbackRescuePlugin().on_hook(
        CanonicalHook.POST_TOOL_USE,
        logger=logging.getLogger("test"),
        withheld_report_agent_id="agent-abc",
        transcript_path="session.jsonl",
        parent_tool_call_id="outer",
    )
    assert isinstance(result, HookResult)
    assert "the report" in result.notes[0]
