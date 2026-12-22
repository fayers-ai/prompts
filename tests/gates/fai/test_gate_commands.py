"""Tests that command and shortcut text gates on the fai commands and keys."""

from __future__ import annotations

from fai_core import FrontendCapability
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub
from support.frontends.pi_copy import (
    assert_copy_renders_as_pi,
    shared_source as _source,
)

_AFK = "skills/afk/SKILL.md"
_SKILL_USAGE = "rules/002-skill-usage.md"
_REPLIES = "rules/main-replies.md"
_SOURCES = (_AFK, _SKILL_USAGE, _REPLIES)
_KEY = "ctrl+shift+y"
_WITH_BUNDLES = Pi.capabilities | {FrontendCapability.ROLE_BUNDLES}
_NO_BUNDLES = Pi.capabilities - {FrontendCapability.ROLE_BUNDLES}


@pytest.mark.real_prompts
def test_frontend_copying_pi_renders_pi_text(monkeypatch: pytest.MonkeyPatch) -> None:
    assert_copy_renders_as_pi(monkeypatch, _SOURCES)


def test_afk_command_is_offered_as_a_way_to_start_afk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(monkeypatch, Pi, capabilities=_NO_BUNDLES)
    features = features_stub(commands=["/afk"])
    text = render_text(_source(_SKILL_USAGE), frontend, features)
    assert "or runs `/afk`" in text


@pytest.mark.parametrize("command", ["/status", "/state"])
def test_progress_clause_names_the_shipped_status_command(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    frontend = new_frontend(monkeypatch, Pi, capabilities=_NO_BUNDLES)
    features = features_stub(commands=[command])
    text = render_text(_source(_REPLIES), frontend, features)
    assert f"as `{command}` shows progress on demand" in text


@pytest.mark.parametrize("has_key", [False, True])
def test_back_text_names_the_shortcut_only_where_the_key_ships(
    monkeypatch: pytest.MonkeyPatch, *, has_key: bool
) -> None:
    frontend = new_frontend(monkeypatch, Pi, capabilities=_NO_BUNDLES)
    features = features_stub(
        commands=["/back"], features=[f"key:{_KEY}"] if has_key else []
    )
    text = render_text(_source(_AFK), frontend, features)
    assert "runs `/back`" in text
    assert (f"runs `/back` or presses {_KEY}" in text) is has_key
    assert (_KEY in text) is has_key


def test_role_bundles_without_fai_commands_names_no_command_or_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(monkeypatch, Pi, capabilities=_WITH_BUNDLES)
    features = features_stub(plugin_on=False)
    texts = {
        relative: render_text(_source(relative), frontend, features)
        for relative in _SOURCES
    }
    for relative in (_AFK, _SKILL_USAGE):
        assert "says they are back" in texts[relative], relative
    for relative, text in texts.items():
        for name in ("`/afk`", "`/back`", "`/status`", "`/state`", _KEY):
            assert name not in text, (relative, name)
