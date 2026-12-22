"""Tests that the asks text gates on the fai `asks` tool and its `options` param."""

from __future__ import annotations

from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub
from support.frontends.pi_copy import (
    assert_copy_renders_as_pi,
    shared_source as _source,
)

_SOURCES = ("skills/afk/SKILL.md", "rules/main-replies.md")
_WITH_BUNDLES = Pi.capabilities | {FrontendCapability.ROLE_BUNDLES}
_NO_BUNDLES = Pi.capabilities - {FrontendCapability.ROLE_BUNDLES}


@pytest.mark.real_prompts
def test_frontend_copying_pi_renders_pi_text(monkeypatch: pytest.MonkeyPatch) -> None:
    assert_copy_renders_as_pi(monkeypatch, _SOURCES)


def test_role_bundles_without_asks_tool_asks_through_the_question_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(monkeypatch, Pi, capabilities=_WITH_BUNDLES)
    text = render_text(_source(_SOURCES[0]), frontend, features_stub())
    assert "ask once through the question tool" in text
    assert "pin it once with the `asks` tool" not in text


def test_asks_tool_without_role_bundles_forbids_asking_outside_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(monkeypatch, Pi, capabilities=_NO_BUNDLES)
    text = render_text(_source(_SOURCES[0]), frontend, features_stub(tools=["asks"]))
    assert "MUST NOT ask the user a question outside the `asks` tool" in text
    assert "Each later message MUST restate the pending ask" not in text


def test_no_asks_tool_restates_pending_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    frontend = new_frontend(monkeypatch, Pi, capabilities=_WITH_BUNDLES)
    text = render_text(_source(_SOURCES[1]), frontend, features_stub())
    assert "MUST restate EVERY pending ask in full" in text
    assert "MUST pin each pending ask with the `asks` tool" not in text


@pytest.mark.parametrize("has_options", [False, True])
def test_options_line_follows_the_asks_options_param(
    monkeypatch: pytest.MonkeyPatch, *, has_options: bool
) -> None:
    frontend = new_frontend(monkeypatch, Pi, capabilities=_NO_BUNDLES)
    params = ("action", "text", "options") if has_options else ("action", "text")
    features = features_stub(tools=[("asks", ToolRole.ASK_QUESTION, params)])
    text = render_text(_source(_SOURCES[1]), frontend, features)
    assert "MUST pin each pending ask with the `asks` tool" in text
    assert ("MUST pass 2+ `options` on `asks add`" in text) is has_options
