"""Tests that prompt text gates on core frontend capabilities, not frontend names."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts import frontends
from llm_prompts.render.template import substitute_variables

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[2]
_SHARED = _ROOT / "src" / "llm_prompts" / "prompts" / "shared"
_NAME_CHECK_ALLOWLIST = _ROOT / ".github" / "name-check-allowlist.json"
_AGENT_ALLOWLIST = (
    _ROOT / "src" / "llm_prompts" / "render" / "lint" / "agent_allowlist.json"
)
_PROMPTS_PREFIX = "src/llm_prompts/prompts/"

_NEW_NAME = "futurefront"
_NEW_DISPLAY = "Future Front"


def test_agent_allowlist_is_empty() -> None:
    assert json.loads(_AGENT_ALLOWLIST.read_text(encoding="utf-8")) == {}


def test_name_check_allowlist_has_no_prompt_text_entry() -> None:
    entries = json.loads(_NAME_CHECK_ALLOWLIST.read_text(encoding="utf-8"))
    assert [
        key
        for key in entries
        if key.startswith(_PROMPTS_PREFIX) and not key.endswith(".py")
    ] == []


def _copy_under_new_name(
    monkeypatch: pytest.MonkeyPatch, original: type[Frontend]
) -> type[Frontend]:
    """Register an overlay frontend that declares what ``original`` declares."""
    copy = type(
        "FutureFront",
        (original,),
        {"name": _NEW_NAME, "display_name": _NEW_DISPLAY},
    )
    shipped = frontends.load()
    monkeypatch.setattr(frontends, "load", lambda: {**shipped, _NEW_NAME: copy})
    return copy


def _render(source: str, frontend: type[Frontend]) -> str:
    return substitute_variables(source, {"AGENT": frontend.name})


@pytest.mark.real_prompts
@pytest.mark.parametrize("original", [Pi, ClaudeCode], ids=lambda c: c.name)
def test_overlay_frontend_copying_a_frontend_renders_its_text(
    monkeypatch: pytest.MonkeyPatch, original: type[Frontend]
) -> None:
    copy = _copy_under_new_name(monkeypatch, original)
    sources = sorted(_SHARED.rglob("*.md"))
    assert sources
    differing = []
    for path in sources:
        text = path.read_text(encoding="utf-8")
        renamed = (
            _render(text, copy)
            .replace(_NEW_DISPLAY, original.display_name)
            .replace(_NEW_NAME, original.name)
        )
        if renamed != _render(text, original):
            differing.append(str(path.relative_to(_SHARED)))
    assert differing == []
