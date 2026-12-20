"""Tests that templates read frontend facts from core, not old variables."""

from __future__ import annotations

from pathlib import Path
import re

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_PROMPTS = _ROOT / "src" / "llm_prompts" / "prompts" / "shared"

_TEMPLATES = (
    "workflows/confidence.md",
    "workflows/pre-start.md",
    "rules/agent-teams.md",
    "includes/team-member-tail.md",
    "rules/ask-user.md",
    "agents/reviewer.md",
    "rules/coding.md",
    "includes/team-constraints.md",
    "skills/pre-implementation/SKILL.md",
    "skills/session-end/reflect.md",
    "skills/session-end/SKILL.md",
)

_OLD_VARIABLE = re.compile(r"\{\{\s*(TOOL_[A-Z_]+|AGENT|RULE_FILES)\s*\}\}")


@pytest.mark.parametrize("template", _TEMPLATES)
def test_template_holds_no_old_frontend_variable(template: str) -> None:
    text = (_PROMPTS / template).read_text()
    assert _OLD_VARIABLE.findall(text) == []
