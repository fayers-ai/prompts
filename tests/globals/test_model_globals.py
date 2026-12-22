"""Tests for the template globals that read the models a frontend reaches."""

from __future__ import annotations

from fai_core import ForkParam, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

from llm_prompts import frontends
from llm_prompts.render.core.models import frontend_cross_author_delegates

_CROSS_AUTHOR = "{% if cross_author_delegates() %}yes{% endif %}"


def _tier(level: str) -> str:
    return f'{{{{ delegate_tier("{level}") }}}}'


@pytest.mark.parametrize(
    ("frontend", "level", "tier"),
    [
        (ClaudeCode, "frontier", "Opus"),
        (Codex, "frontier", "Astra"),
        (ClaudeCode, "low", "Haiku"),
    ],
)
def test_delegate_tier_names_the_tier_the_reachable_models_share(
    frontend: type, level: str, tier: str
) -> None:
    assert render_text(_tier(level), frontend) == tier


def test_delegate_tier_is_generic_where_the_models_share_no_tier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert render_text(_tier("frontier"), Pi) == "Judgment"
    unreached = new_frontend(monkeypatch, like=Kiro)
    names = [
        render_text(_tier(level), unreached) for level in ("low", "mid", "frontier")
    ]
    assert names == ["Lookup", "Mechanical", "Judgment"]


def test_delegate_tier_rejects_an_unknown_level() -> None:
    with pytest.raises(ValueError, match="top"):
        render_text(_tier("top"), Pi)


def test_cross_author_delegates_needs_a_settable_model_and_two_authors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    no_native = new_frontend(monkeypatch, fork_params=())
    with_model = features_stub([("fork", ToolRole.SPAWN_AGENT, ("model",))])
    without_model = features_stub([("fork", ToolRole.SPAWN_AGENT)])
    assert render_text(_CROSS_AUTHOR, no_native, with_model) == "yes"
    assert render_text(_CROSS_AUTHOR, no_native, without_model) == ""

    native = new_frontend(monkeypatch, fork_params=(ForkParam.MODEL,))
    assert render_text(_CROSS_AUTHOR, native, without_model) == "yes"
    assert render_text(_CROSS_AUTHOR, ClaudeCode) == ""


def test_cross_author_delegates_without_a_render_context_matches_the_render() -> None:
    for frontend in frontends.load().values():
        rendered = render_text(_CROSS_AUTHOR, frontend) == "yes"
        assert frontend_cross_author_delegates(frontend) is rendered, frontend.name
