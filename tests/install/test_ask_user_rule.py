"""Tests for where the ask-user rule loads."""

from pathlib import Path

from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.install import _passes_gate

PROMPTS = Path(__file__).parents[2] / "src/llm_prompts/prompts"


@pytest.mark.real_prompts
def test_pi_installs_the_rule_with_its_ask_user_tool() -> None:
    assert _passes_gate(
        PROMPTS / "shared/rules/ask-user.md", deferred=True, target=Pi.name
    )
