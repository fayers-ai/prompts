"""Tests that messaging text gates on the tool it names, not on missing messaging."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[3]
_SHARED = _ROOT / "src" / "llm_prompts" / "prompts" / "shared"
_DELEGATION = "rules/delegation.md"
_CROSS_SESSION = "rules/cross-session.md"
_REASONER = "agents/reasoner.md"
_WORKER = "agents/worker.md"
_REVIEWER = "agents/reviewer.md"
_LIVE = "skills/handoff/live.md"
_SOURCES = (_DELEGATION, _CROSS_SESSION, _REASONER, _WORKER, _REVIEWER, _LIVE)

pytestmark = pytest.mark.real_prompts


def _source(relative: str) -> str:
    return (_SHARED / relative).read_text(encoding="utf-8")


def _messaging_copy(monkeypatch: pytest.MonkeyPatch, **tools: str) -> type[Frontend]:
    """Return a Pi copy whose native tools also fill these roles, by role name."""
    native_tools = {
        **Pi.native_tools,
        **{ToolRole[role]: name for role, name in tools.items()},
    }
    return new_frontend(monkeypatch, Pi, native_tools=native_tools)


@pytest.mark.usefixtures("herdr_stub")
def test_frontend_copying_pi_renders_pi_text(monkeypatch: pytest.MonkeyPatch) -> None:
    copy = new_frontend(monkeypatch, Pi)
    features = build_features(Pi, prompt_roots())
    differing = [
        relative
        for relative in _SOURCES
        if render_text(_source(relative), copy, features)
        .replace(copy.display_name, Pi.display_name)
        .replace(copy.name, Pi.name)
        != render_text(_source(relative), Pi, features)
    ]
    assert not differing


@pytest.mark.parametrize("has_checkpoint", [False, True])
def test_rewind_line_follows_the_checkpoint_tool(
    monkeypatch: pytest.MonkeyPatch, *, has_checkpoint: bool
) -> None:
    copy = new_frontend(monkeypatch, Pi)
    assert FrontendCapability.AGENT_MESSAGING not in copy.capabilities
    features = features_stub(tools=["checkpoint"] if has_checkpoint else [])
    text = render_text(_source(_DELEGATION), copy, features)
    assert ("SHOULD `checkpoint rewind` it once acted on" in text) is has_checkpoint


def test_reasoner_names_the_send_message_tool_of_the_frontend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = _messaging_copy(monkeypatch, SEND_MESSAGE="PostMessage")
    text = render_text(_source(_REASONER), copy)
    assert "`PostMessage` it once to `coordinator`" in text


@pytest.mark.usefixtures("herdr_stub")
def test_live_handoff_names_the_agent_tools_and_binary_of_the_frontend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = _messaging_copy(
        monkeypatch, SEND_MESSAGE="PostMessage", LIST_AGENTS="AgentList"
    )
    text = render_text(_source(_LIVE), copy)
    assert "`AgentList` shows it unnamed" in text
    assert f"--kind {copy.cli().binary} " in text


@pytest.mark.parametrize("relative", [_WORKER, _REVIEWER])
def test_delegate_agents_name_the_send_message_tool_of_the_frontend(
    monkeypatch: pytest.MonkeyPatch, relative: str
) -> None:
    copy = _messaging_copy(monkeypatch, SEND_MESSAGE="PostMessage")
    text = render_text(_source(relative), copy)
    assert "`PostMessage` `coordinator`" in text
