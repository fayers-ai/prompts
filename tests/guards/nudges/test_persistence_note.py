from __future__ import annotations

import logging

from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.state.track.memory import record_mcp_call
import pytest

from llm_prompts.guards.nudges.persistence import PersistencePlugin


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
