"""Tests that rendered skills keep their frontmatter closed."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from llm_prompts.render_template import substitute_template

PROMPTS = Path(__file__).parent.parent / "src/llm_prompts/prompts"


@pytest.mark.parametrize("agent", ["claude-code", "codex", "kiro", "opencode", "pi"])
def test_every_skill_closes_frontmatter_on_its_own_line(agent: str) -> None:
    for skill in (PROMPTS / "shared/skills").glob("*/SKILL.md"):
        rendered = substitute_template(str(skill), str(PROMPTS / agent / "vars.json"))
        assert re.match(r"---\n.*?\n---\n", rendered, re.DOTALL), skill
