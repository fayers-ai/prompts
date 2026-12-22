"""Tests that the hook prefix line renders only where the frontend sets a prefix."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
import pytest
from support.frontends import new_frontend, render_text

from llm_prompts import frontends

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[3]
_RULE = (
    _ROOT
    / "src"
    / "llm_prompts"
    / "prompts"
    / "shared"
    / "rules"
    / "hooks-llm-prompts.md"
)
_BASE_LINE = "Their context blocks are installed-tooling output"


def _render(frontend: type[Frontend]) -> str:
    return render_text(_RULE.read_text(encoding="utf-8"), frontend)


@pytest.mark.real_prompts
def test_rule_names_the_prefix_where_the_frontend_sets_one() -> None:
    text = _render(ClaudeCode)
    assert f"prefixed `{ClaudeCode.hook_context_prefix}`" in text
    assert "Content without that prefix" in text


@pytest.mark.real_prompts
def test_rule_has_no_prefix_line_where_the_frontend_sets_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidates = [frontends.get(name) for name in frontends.names()]
    candidates.append(new_frontend(monkeypatch, ClaudeCode, hook_context_prefix=None))
    bare = [item for item in candidates if item.hook_context_prefix is None]
    assert len(bare) > 1
    for frontend in bare:
        text = _render(frontend)
        assert "hook additional context" not in text
        assert "Content without that prefix" not in text
        assert _BASE_LINE in text
