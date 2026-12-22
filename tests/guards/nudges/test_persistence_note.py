from __future__ import annotations

import logging

from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool, PluginScope
from cline_hooks.state.track.memory import record_mcp_call
import pytest

from llm_prompts.guards.nudges.persistence import PersistencePlugin
from llm_prompts.guards.nudges.tracking import TrackingPlugin
from llm_prompts.guards.nudges.turns import mark_edited


@pytest.mark.parametrize(
    ("tool", "raw_tool", "result", "note"),
    [
        ("execute_command", "bash", "a.txt\n\nexit 1", "Failed tool call `bash`. If"),
        ("read_file", "Read", "no such file", "Failed tool call `read_file`. If"),
        ("checkpoint", "checkpoint", "Rewind costs more than it saves", None),
        ("execute_command", "bash", "Tool execution was blocked\n\nexit 1", None),
    ],
)
def test_failure_note_label_and_error(
    tool: str, raw_tool: str, result: str, note: str | None
) -> None:
    record_mcp_call("task-1", "memory", "read_graph")
    hook_result = PersistencePlugin().on_hook(
        PluginScope.TOOL_FAILED,
        logger=logging.getLogger(),
        task_id="task-1",
        tool_name=tool,
        raw_tool_name=raw_tool,
        tool_result=result,
    )
    got = hook_result.notes[0] if hook_result else None
    assert (got is None) if note is None else (got or "").startswith(note)


def test_an_edit_observation_write_clears_the_session_end_warning() -> None:
    mark_edited("task-1")
    TrackingPlugin().on_hook(
        PluginScope.TRACK_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id="task-1",
        tool_name=CanonicalTool.MCP,
        mcp_tool_name="edit_observation",
        parameters={"server_name": "memory", "tool_name": "edit_observation"},
    )
    result = PersistencePlugin().on_hook(
        CanonicalHook.POST_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id="task-1",
        tool_name="use_skill",
        parameters={"skill": "session-end"},
    )
    assert result is None
