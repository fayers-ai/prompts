"""Tests that the guards read their frontend facts from fai-core."""

from __future__ import annotations

import logging
import os
import time
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.protocol import set_protocol
from cline_hooks.frontends.claude_code.protocol import ClaudeCodeProtocol
from cline_hooks.frontends.pi.protocol import PiProtocol
from cline_hooks.state.files.tool_usage import record_tool_use
from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.opencode import Opencode
from fai_core.definitions.ai.frontends.pi import Pi
from support.frontends import new_frontend

from llm_prompts.guards.delegation.delegation import DelegationPlugin
from llm_prompts.guards.full_read import FullReadGuard
from llm_prompts.guards.tools.research import (
    DEFAULT_RESEARCH_TRACE_HEADER,
    research_trace_header,
)
from llm_prompts.guards.tools.tool_usage import ToolUsagePlugin

if TYPE_CHECKING:
    from pathlib import Path

    from cline_hooks.core.plugin import HookResult
    import pytest

LOGGER = logging.getLogger("test")
_NAMES = ("mcp__srv__read_graph", "mcp__srv__IssueGetItem")


def _block_body() -> str | None:
    """Return the tool-usage startup block body."""
    blocks = ToolUsagePlugin().startup_blocks(["/ws"])
    if not blocks:
        return None
    return blocks[0].body(None)


def _seed_tools(frontend: str) -> None:
    for name in _NAMES:
        record_tool_use(frontend, name, time.time())


def test_a_deferred_loading_frontend_is_told_to_use_one_tool_search_select(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(FRONTEND_ENV_KEY, ClaudeCode.name)
    set_protocol(ClaudeCodeProtocol())
    _seed_tools(ClaudeCode.name)

    body = _block_body()

    assert body is not None
    tool_search = ClaudeCode.tool_name(ToolRole.TOOL_SEARCH)
    assert f"one {tool_search} `select:` call" in body
    assert ",".join(sorted(_NAMES)) in body


def test_a_code_mode_frontend_gets_each_name_as_a_tools_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(FRONTEND_ENV_KEY, Pi.name)
    set_protocol(PiProtocol())
    _seed_tools(Pi.name)

    body = _block_body()

    assert body is not None
    assert FrontendCapability.DEFERRED_TOOL_LOADING not in Pi.capabilities
    assert all(f"`tools.{name}`" in body for name in _NAMES)


def test_a_frontend_with_neither_deferred_loading_nor_code_mode_gets_no_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plain = new_frontend(
        monkeypatch,
        capabilities=Pi.capabilities
        - {FrontendCapability.CODE_MODE, FrontendCapability.DEFERRED_TOOL_LOADING},
    )
    monkeypatch.setenv(FRONTEND_ENV_KEY, plain.name)
    set_protocol(PiProtocol())
    _seed_tools(plain.name)

    assert _block_body() is None


def test_the_research_header_says_the_user_sees_hook_output_where_it_is_a_fact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = new_frontend(
        monkeypatch,
        capabilities=Pi.capabilities | {FrontendCapability.USER_SEES_HOOK_OUTPUT},
    )
    monkeypatch.setenv(FRONTEND_ENV_KEY, seen.name)
    set_protocol(PiProtocol())

    assert "the user already sees this hook's raw output" in research_trace_header()


def test_the_research_header_in_a_pi_session_is_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(FRONTEND_ENV_KEY, Pi.name)
    set_protocol(PiProtocol())

    assert research_trace_header() == DEFAULT_RESEARCH_TRACE_HEADER


def _first_edit_nudge(monkeypatch: pytest.MonkeyPatch, frontend: str) -> object:
    for key in list(os.environ):
        monkeypatch.delenv(key)
    monkeypatch.setenv(FRONTEND_ENV_KEY, frontend)
    monkeypatch.setenv(ClaudeCode.task_list_env, "1")
    return DelegationPlugin().on_hook(
        "PreToolUse",
        logger=LOGGER,
        task_id="task-1",
        tool_name="replace_in_file",
        parameters={},
        workspace_roots=[],
        agent_type="",
        agent_id=None,
    )


def test_the_delegation_nudge_fires_where_the_frontend_has_agent_messaging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert FrontendCapability.AGENT_MESSAGING in ClaudeCode.capabilities

    assert _first_edit_nudge(monkeypatch, ClaudeCode.name) is not None


def test_the_delegation_nudge_stays_quiet_in_a_frontend_without_agent_messaging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert FrontendCapability.AGENT_MESSAGING not in Pi.capabilities

    assert _first_edit_nudge(monkeypatch, Pi.name) is None


def test_the_full_read_guard_covers_the_rules_folder_under_a_new_frontends_base_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new_frontend(monkeypatch, base_path=".acme")
    monkeypatch.setenv(FRONTEND_ENV_KEY, Pi.name)
    rule = tmp_path / ".acme" / "rules" / "shell.md"
    rule.parent.mkdir(parents=True)
    rule.write_text("".join(f"line {n}\n" for n in range(1, 21)))

    result = FullReadGuard().on_hook(
        "PreShell",
        logger=LOGGER,
        task_id="t",
        command=f"head -5 {rule}",
        workspace_roots=[str(tmp_path)],
    )

    assert result is not None
    assert result.block or result.updated_input or result.notes


def _head_rule(tmp_path: Path, *folder: str) -> HookResult | None:
    rule = tmp_path.joinpath(*folder, "rules", "shell.md")
    rule.parent.mkdir(parents=True)
    rule.write_text("".join(f"line {n}\n" for n in range(1, 21)))
    return FullReadGuard().on_hook(
        "PreShell",
        logger=LOGGER,
        task_id="t",
        command=f"head -5 {rule}",
        workspace_roots=[str(tmp_path)],
    )


def test_the_full_read_guard_covers_opencodes_folder_under_dot_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FRONTEND_ENV_KEY, Pi.name)
    result = _head_rule(tmp_path, *Opencode.base_path.split("/"))
    assert result is not None
    assert result.block or result.updated_input or result.notes


def test_the_full_read_guard_skips_another_tools_folder_under_dot_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FRONTEND_ENV_KEY, Pi.name)
    result = _head_rule(tmp_path, ".config", "other-tool")
    assert result is None or not (result.block or result.updated_input or result.notes)
