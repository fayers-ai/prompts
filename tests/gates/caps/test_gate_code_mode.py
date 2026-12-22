"""Tests that code-mode prompt text gates on the CODE_RUN tool role."""

from __future__ import annotations

from pathlib import Path
import re
from typing import TYPE_CHECKING

from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[3]
_SHARED = _ROOT / "src" / "llm_prompts" / "prompts" / "shared"
_TOOL = "run_js"
_RETRY = "short-backoff retry loop"
_TIMER = "background delegate timer"
_MEMORY_SEARCHES = "start-up memory searches"

pytestmark = pytest.mark.real_prompts


def _render(relative: str, frontend: type[Frontend]) -> str:
    return render_text((_SHARED / relative).read_text(encoding="utf-8"), frontend)


def _shell(frontend: type[Frontend]) -> str:
    return _render("rules/coding-shell.md", frontend)


def _session_start(frontend: type[Frontend]) -> str:
    return _render("skills/session-start/SKILL.md", frontend)


def _sentence(text: str, marker: str) -> str:
    """Return the sentence of ``text`` that holds ``marker``, or an empty string."""
    flat = " ".join(text.split()).replace("etc.", "etc")
    found = re.search(rf"[^.]*{re.escape(marker)}[^.]*\.", flat)
    return found.group(0) if found else ""


def _switch_on(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ClaudeCode.code_mode_env
    monkeypatch.setenv(ClaudeCode.code_mode_env, "1")


def _with_tool(like: type[Frontend], monkeypatch: pytest.MonkeyPatch) -> type[Frontend]:
    tools = {**like.native_tools, ToolRole.CODE_RUN: _TOOL}
    return new_frontend(monkeypatch, like, native_tools=tools)


def _without_tool(
    like: type[Frontend], monkeypatch: pytest.MonkeyPatch
) -> type[Frontend]:
    tools = {
        role: name
        for role, name in like.native_tools.items()
        if role != ToolRole.CODE_RUN
    }
    return new_frontend(monkeypatch, like, native_tools=tools)


def test_retry_loop_exception_names_the_frontends_code_run_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _switch_on(monkeypatch)
    for frontend in (Pi, ClaudeCode, _with_tool(ClaudeCode, monkeypatch)):
        sentence = _sentence(_shell(frontend), _RETRY)
        assert frontend.native_tools[ToolRole.CODE_RUN] in sentence


def test_no_code_run_role_means_no_code_mode_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _switch_on(monkeypatch)
    codex = Codex
    pi_without = _without_tool(Pi, monkeypatch)
    assert ToolRole.CODE_RUN not in codex.native_tools
    for frontend in (codex, pi_without):
        assert _RETRY not in " ".join(_shell(frontend).split())
        searches = _sentence(_session_start(frontend), _MEMORY_SEARCHES)
        assert searches
        assert "script" not in searches
        for tool in (Pi.native_tools[ToolRole.CODE_RUN], "REPL"):
            assert tool not in _session_start(frontend)


def test_session_start_routes_memory_tools_through_the_code_run_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = _with_tool(Pi, monkeypatch)
    text = _session_start(copy)
    assert _TOOL in _sentence(text, "Call memory tools")
    assert f"{Pi.name} runs" not in text


def test_session_start_batches_memory_searches_in_one_code_run_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _switch_on(monkeypatch)
    for frontend in (Pi, ClaudeCode, _with_tool(ClaudeCode, monkeypatch)):
        searches = _sentence(_session_start(frontend), _MEMORY_SEARCHES)
        assert frontend.native_tools[ToolRole.CODE_RUN] in searches


def test_delegate_timer_exception_follows_agent_messaging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _switch_on(monkeypatch)
    for frontend in (
        ClaudeCode,
        Pi,
        Codex,
        _without_tool(ClaudeCode, monkeypatch),
    ):
        has_timer = _TIMER in " ".join(_shell(frontend).split())
        messaging = FrontendCapability.AGENT_MESSAGING in frontend.capabilities
        assert has_timer == messaging


def test_code_mode_switch_unset_names_no_repl_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert ClaudeCode.code_mode_env
    monkeypatch.delenv(ClaudeCode.code_mode_env, raising=False)
    repl = ClaudeCode.native_tools[ToolRole.CODE_RUN]
    assert repl not in _shell(ClaudeCode)
    assert repl not in _session_start(ClaudeCode)
