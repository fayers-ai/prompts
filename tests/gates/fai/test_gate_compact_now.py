"""Tests that the compact_now text gates on the fai tool, not on ROLE_BUNDLES."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

if TYPE_CHECKING:
    import pytest

_SKILLS = (
    Path(__file__).resolve().parents[3] / "src" / "llm_prompts" / "prompts" / "shared"
)
_COMPACT = ("compact_now", None, ("instructions",))
_SCOPE_FILES = (
    "skills/handoff/SKILL.md",
    "skills/eagle-vision/SKILL.md",
    "rules/planning.md",
    "skills/pickup/SKILL.md",
    "skills/session-end/SKILL.md",
    "skills/refine-plan/plan.md",
)


def _render(relative: str, frontend: type, features: object) -> str:
    source = (_SKILLS / relative).read_text(encoding="utf-8")
    return render_text(source, frontend, features)


def test_new_frontend_renders_the_scope_files_like_pi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    for relative in _SCOPE_FILES:
        assert _render(relative, copy, features_stub()) == _render(
            relative, Pi, features_stub()
        )


def test_frontend_with_role_bundles_but_no_compact_tool_hands_off_to_a_new_lead() -> (
    None
):
    text = _render("skills/eagle-vision/SKILL.md", Pi, features_stub())
    assert "hand off to a new lead every 3-4 waves" in text


def test_frontend_with_compact_tool_but_no_role_bundles_compacts_between_phases() -> (
    None
):
    text = _render("skills/refine-plan/plan.md", Codex, features_stub([_COMPACT]))
    assert "then run `compact_now` and continue" in text


def test_handoff_names_the_instructions_param_only_where_the_tool_has_it() -> None:
    source = "skills/handoff/SKILL.md"
    with_param = _render(source, Codex, features_stub([_COMPACT]))
    without_param = _render(source, Codex, features_stub(["compact_now"]))
    assert "pass the doc as the `compact_now` `instructions`" in with_param
    assert "pass the doc as the `compact_now` `instructions`" not in without_param


def test_handoff_description_offers_compaction_where_the_tool_has_instructions() -> (
    None
):
    text = _render("skills/handoff/SKILL.md", Codex, features_stub([_COMPACT]))
    assert "Compact the context into a summary and continue" in text


def test_planning_falls_back_to_handoff_when_the_plugin_is_off() -> None:
    text = _render("rules/planning.md", Pi, features_stub(plugin_on=False))
    assert "a lead session MUST run `handoff` at the next task boundary" in text


def test_pickup_compacts_with_handoff_where_the_tool_exists() -> None:
    text = _render("skills/pickup/SKILL.md", Codex, features_stub([_COMPACT]))
    assert "compact with `handoff` and continue" in text
