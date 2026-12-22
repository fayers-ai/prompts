"""Tests that delegate tier and reviewer text follows the models a frontend reaches."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text

from llm_prompts import frontends
from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[3]
_SHARED = _ROOT / "src" / "llm_prompts" / "prompts" / "shared"
_DELEGATION = "rules/delegation.md"
_LEAD = "skills/lead/SKILL.md"
_REASONER = "agents/reasoner.md"
_TIER_SOURCES = (_DELEGATION, _LEAD, _REASONER)
_REVIEWER_SOURCES = (
    _LEAD,
    "skills/llm-prompts/contribute.md",
    "rules/002-skill-usage.md",
)

pytestmark = pytest.mark.real_prompts


def _render(
    relative: str, frontend: type[Frontend], features: object | None = None
) -> str:
    source = (_SHARED / relative).read_text(encoding="utf-8")
    return render_text(source, frontend, features)


@pytest.mark.parametrize(
    ("relative", "frontend", "phrases"),
    [
        (_DELEGATION, ClaudeCode, ("**Opus**", "**Sonnet**", "**Haiku**")),
        (_DELEGATION, Pi, ("- Judgment (", "- Mechanical (", "- Lookup (")),
        (_LEAD, ClaudeCode, ("a Sonnet tier", "review on Opus")),
        (_LEAD, Pi, ("the Mechanical tier", "the Judgment tier")),
        (_REASONER, ClaudeCode, ("Opus judgment seat",)),
        (_REASONER, Pi, ("Judgment seat",)),
    ],
)
def test_tier_text_names_the_tiers_of_the_frontend_models(
    relative: str, frontend: type[Frontend], phrases: tuple[str, ...]
) -> None:
    text = _render(relative, frontend)
    for phrase in phrases:
        assert phrase in text


@pytest.mark.parametrize(
    ("relative", "lead_ins"),
    [
        (
            _DELEGATION,
            (
                "- MUST delegate complex thought to an ",
                "  - **",
                "- On open design questions, SHOULD send ",
                "- Within ",
            ),
        ),
        (_LEAD, ("  and only design or review on ",)),
        (_REASONER, ("description: ", "You are the reasoner: the ")),
    ],
)
def test_codex_names_astra_where_claude_code_names_opus(
    relative: str, lead_ins: tuple[str, ...]
) -> None:
    claude = _render(relative, ClaudeCode).splitlines()
    codex = _render(relative, Codex).splitlines()

    for lead_in in lead_ins:
        assert any(line.startswith(f"{lead_in}Opus") for line in claude), lead_in
        assert any(line.startswith(f"{lead_in}Astra") for line in codex), lead_in
    assert not [line for line in codex if "Opus" in line]


def test_no_render_doubles_the_generic_judgment_tier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    acme = new_frontend(monkeypatch)
    monkeypatch.setattr(acme, "model_providers", frozenset())
    for name in frontends.names():
        for relative in _TIER_SOURCES:
            text = " ".join(_render(relative, frontends.get(name)).split())
            assert "judgment judgment" not in text.lower(), (name, relative)


def test_copy_of_pi_renders_the_tier_and_reviewer_text_as_pi_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    features = build_features(Pi, prompt_roots())
    copy = new_frontend(monkeypatch, Pi)
    for relative in dict.fromkeys(_TIER_SOURCES + _REVIEWER_SOURCES):
        text = _render(relative, copy, features).replace(copy.name, Pi.name)
        text = text.replace(copy.display_name, Pi.display_name)
        assert text == _render(relative, Pi, features), relative


@pytest.mark.parametrize("relative", _REVIEWER_SOURCES)
def test_reviewer_line_asks_for_another_author_only_where_one_is_reachable(
    relative: str,
) -> None:
    by_author = "a model by a different author from the writer's"
    by_model = "a different model from the writer's"
    pi = " ".join(_render(relative, Pi).split())
    claude = " ".join(_render(relative, ClaudeCode).split())

    assert by_author in pi
    assert by_model in claude
    assert by_author not in claude
