"""Tests for where the posthog-exec rule loads."""

from pathlib import Path

import pytest

from llm_prompts.install import _parse_roles, _targets_agent
from llm_prompts.render.template import substitute_template

PROMPTS = Path(__file__).parents[3] / "src/llm_prompts/prompts"
RULE = PROMPTS / "shared/rules/posthog-exec.md"


@pytest.mark.real_prompts
def test_pi_loads_the_rule_only_where_the_posthog_exec_tool_exists() -> None:
    text = substitute_template(str(RULE), str(PROMPTS / "pi/vars.json"))

    assert "when:tool:mcp__posthog__exec" in _parse_roles(text, "posthog-exec.md")


@pytest.mark.real_prompts
def test_other_agents_do_not_install_the_rule() -> None:
    assert _targets_agent(RULE, "pi")
    assert not _targets_agent(RULE, "claude-code")
    assert not _targets_agent(RULE, "codex")
