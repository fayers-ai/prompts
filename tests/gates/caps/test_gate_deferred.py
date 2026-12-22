"""Tests that deferred-tool prompt text gates on DEFERRED_TOOL_LOADING."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text

from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[3]
_SHARED = _ROOT / "src" / "llm_prompts" / "prompts" / "shared"
_MCP_USAGE = "rules/mcp-usage.md"
_ASK_USER = "rules/ask-user.md"
_SESSION_START = "skills/session-start/SKILL.md"
_SEARCH = "find_tools"

pytestmark = pytest.mark.real_prompts


def _render(relative: str, frontend: type[Frontend]) -> str:
    return render_text((_SHARED / relative).read_text(encoding="utf-8"), frontend)


def _flat(relative: str, frontend: type[Frontend]) -> str:
    return " ".join(_render(relative, frontend).split())


def _deferring(
    monkeypatch: pytest.MonkeyPatch, roles: dict[ToolRole, str]
) -> type[Frontend]:
    """Return a Codex copy that defers tool loading and fills ``roles``."""
    return new_frontend(
        monkeypatch,
        Codex,
        capabilities=frozenset(Codex.capabilities)
        | {FrontendCapability.DEFERRED_TOOL_LOADING},
        native_tools={**Codex.native_tools, ToolRole.TOOL_SEARCH: _SEARCH, **roles},
    )


def test_a_pi_copy_renders_the_same_text_as_pi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch, Pi)
    features = build_features(Pi, prompt_roots())
    for relative in (_MCP_USAGE, _ASK_USER, _SESSION_START):
        source = (_SHARED / relative).read_text(encoding="utf-8")
        text = render_text(source, copy, features)
        text = text.replace(copy.display_name, Pi.display_name)
        assert text.replace(copy.name, Pi.name) == render_text(source, Pi, features)


def test_no_deferred_tool_loading_means_no_deferred_tool_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch, Codex)
    assert FrontendCapability.DEFERRED_TOOL_LOADING not in copy.capabilities
    assert FrontendCapability.ROLE_BUNDLES not in copy.capabilities
    assert "Where tools are deferred" not in _flat(_MCP_USAGE, copy)
    assert "select:" not in _flat(_SESSION_START, copy)


def test_mcp_usage_names_the_frontends_tool_search_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = _deferring(monkeypatch, {})
    assert f"in one `{_SEARCH}` call" in _flat(_MCP_USAGE, copy)


def test_ask_user_loads_the_ask_tool_through_tool_search_only_where_deferred(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    line = f"via `{_SEARCH}` with `select:ask` first"
    roles = {ToolRole.ASK_QUESTION: "ask"}
    assert line in _flat(_ASK_USER, _deferring(monkeypatch, roles))
    eager = new_frontend(
        monkeypatch,
        Codex,
        native_tools={**Codex.native_tools, ToolRole.TOOL_SEARCH: _SEARCH, **roles},
    )
    assert line not in _flat(_ASK_USER, eager)


def test_session_start_preloads_the_message_and_stop_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    roles = {ToolRole.SEND_MESSAGE: "msg", ToolRole.STOP_AGENT: "halt"}
    copy = _deferring(monkeypatch, roles)
    assert "`select:msg,halt`" in _flat(_SESSION_START, copy)


def test_session_start_preloads_only_the_tools_the_frontend_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = _deferring(monkeypatch, {ToolRole.STOP_AGENT: "halt"})
    assert ToolRole.SEND_MESSAGE not in copy.native_tools
    assert "`select:halt`" in _flat(_SESSION_START, copy)


def test_session_start_names_no_frontend_in_prose(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch, ClaudeCode, display_name="Acme")
    assert ClaudeCode.display_name not in _flat(_SESSION_START, copy)
