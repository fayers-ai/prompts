"""Tests for how the verify-before-acting rule lists the user's own repos."""

from pathlib import Path

import pytest

from llm_prompts.render.template import substitute_template
from llm_prompts.size.limits import MAX_LINE_CHARS

PROMPTS = Path(__file__).parents[3] / "src/llm_prompts/prompts"
VARS = sorted(p for p in PROMPTS.glob("*/vars.json") if p.parent.name != "shared")


@pytest.mark.real_prompts
@pytest.mark.parametrize("vars_path", VARS, ids=lambda p: p.parent.name)
def test_a_long_own_repos_list_wraps_within_the_line_limit(
    isolated_config_dir: Path, vars_path: Path
) -> None:
    repos = [f"some-owner/repository-number-{n}" for n in range(30)]
    (isolated_config_dir / "config.toml").write_text(
        "[work]\nown_repos = [{}]\n".format(", ".join(f'"{r}"' for r in repos)),
        encoding="utf-8",
    )

    text = substitute_template(
        str(PROMPTS / "shared/rules/verify-before-acting.md"),
        str(vars_path),
    )

    assert all(r in text for r in repos)
    assert max(len(line) for line in text.splitlines()) <= MAX_LINE_CHARS
