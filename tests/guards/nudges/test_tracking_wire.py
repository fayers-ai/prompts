"""Tests for the tracking of a fai tool call made under its wire name."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from cline_hooks.core.vocabulary import CanonicalTool, PluginScope
from cline_hooks.state.store import flush_counts, session_counts
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
import pytest
from support.hooks.plugin_fixtures import (  # ruff: ignore[unused-import]
    canonical_state,
)

from llm_prompts.guards.nudges.tracking import TrackingPlugin
from llm_prompts.render.core.features import runtime_features

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("canonical_state")

TASK = "t"


def test_a_fork_call_under_its_wire_name_is_counted_as_a_reader_fork(
    monkeypatch: pytest.MonkeyPatch, isolated_config_dir: Path
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        "[mods]\nenabled = true\n", encoding="utf-8"
    )
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", ClaudeCode.name)
    wire = runtime_features(ClaudeCode)["tools"]["fork"]["wire"]

    TrackingPlugin().on_hook(
        PluginScope.TRACK_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id=TASK,
        tool_name=CanonicalTool.MCP,
        raw_tool_name=wire,
        mcp_tool_name="fork",
        parameters={"server_name": "fai", "tool_name": "fork", "arguments": {}},
    )
    flush_counts()

    assert session_counts(TASK)["agents"] == {"fork:reader": 1}
