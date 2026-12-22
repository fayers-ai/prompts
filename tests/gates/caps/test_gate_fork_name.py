"""Tests that the reasoner name rule gates on the NAME fork param."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import ForkParam
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text

from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[3]
_REASONER = (
    _ROOT / "src" / "llm_prompts" / "prompts" / "shared" / "agents" / "reasoner.md"
)
pytestmark = pytest.mark.real_prompts


def _render(frontend: type[Frontend], features: object | None = None) -> str:
    return render_text(_REASONER.read_text(encoding="utf-8"), frontend, features)


def _name_rule(frontend: type[Frontend], features: object | None = None) -> str:
    """Return the sentence of the reasoner agent that limits the spawn tool's name."""
    text = " ".join(_render(frontend, features).split())
    end = text.index("needing a standing teammate")
    tool = render_text("{{ tool_name(ToolRole.SPAWN_AGENT) }}", frontend, features)
    return text[text.rindex("- ", 0, text.rindex(f"`{tool}`", 0, end)) : end]


def test_copy_of_pi_renders_the_reasoner_as_pi_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    features = build_features(Pi, prompt_roots())
    copy = new_frontend(monkeypatch, Pi)
    text = _render(copy, features).replace(copy.name, Pi.name)
    text = text.replace(copy.display_name, Pi.display_name)
    assert text == _render(Pi, features)


def test_frontend_with_the_name_fork_param_says_name_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    features = build_features(Pi, prompt_roots())
    copy = new_frontend(monkeypatch, Pi, fork_params=(ForkParam.NAME,))
    for rule in (_name_rule(ClaudeCode), _name_rule(copy, features)):
        assert "refused" in rule
        assert "MUST NOT" not in rule


def test_frontend_without_the_name_fork_param_forbids_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch, ClaudeCode, fork_params=())
    for frontend in (Pi, copy):
        rule = _name_rule(frontend)
        assert "MUST NOT" in rule
        assert "refused" not in rule
