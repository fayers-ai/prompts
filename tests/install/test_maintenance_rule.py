"""Tests for where the maintenance-mode rule loads."""

from pathlib import Path

import pytest

from llm_prompts.install import _parse_roles
from llm_prompts.render.template import substitute_template

PROMPTS = Path(__file__).parents[2] / "src/llm_prompts/prompts"


@pytest.mark.real_prompts
@pytest.mark.parametrize(("agent", "named"), [("pi", False), ("claude-code", True)])
def test_pi_loads_the_rule_only_under_its_dir_and_other_agents_name_the_dir(
    isolated_config_dir: Path, agent: str, named: bool
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[maintenance]\nenabled = true\ndir = "~/maint"\n', encoding="utf-8"
    )

    text = substitute_template(
        str(PROMPTS / "shared/rules/maintenance-mode.md"),
        str(PROMPTS / agent / "vars.json"),
    )

    assert ("`~/maint` or inside it" in text) is named
    if agent == "pi":
        assert "when:cwd:~/maint" in _parse_roles(text, "maintenance-mode.md")
