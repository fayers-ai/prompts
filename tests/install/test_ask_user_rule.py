"""Tests for where the ask-user rule loads."""

from pathlib import Path

import pytest

from llm_prompts.install import _parse_roles
from llm_prompts.render.template import substitute_template

PROMPTS = Path(__file__).parents[2] / "src/llm_prompts/prompts"


@pytest.mark.real_prompts
def test_pi_loads_the_rule_only_where_the_ask_user_tool_exists() -> None:
    text = substitute_template(
        str(PROMPTS / "shared/rules/ask-user.md"), str(PROMPTS / "pi/vars.json")
    )

    assert "when:tool:ask_user" in _parse_roles(text, "ask-user.md")
