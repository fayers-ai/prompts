"""The agent comment prefix comes from `work.comment_prefix`, not a literal."""

from __future__ import annotations

from pathlib import Path

import pytest

from llm_prompts import frontends, install
from llm_prompts.render.template import substitute_variables
from llm_prompts.tools.setup import config_path
from llm_prompts.watch.sources.github_triage import is_expected

PROMPTS = Path(install.__file__).parent.parent / "prompts/shared/skills"
SKILLS = ["llm-prompts/contribute.md", "pr-triage/SKILL.md"]
HUMAN = {"login": "h", "type": "User"}
AGENT = frontends.names()[0]


def _configure(prefix: str) -> None:
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text(f'[work]\ncomment_prefix = "{prefix}"\n', encoding="utf-8")


@pytest.mark.parametrize("skill", SKILLS)
def test_skill_names_the_configured_prefix(skill: str) -> None:
    _configure("[bot] ")

    text = substitute_variables(
        (PROMPTS / skill).read_text(encoding="utf-8"), {"AGENT": AGENT}
    )

    assert "[bot]" in text
    assert "[LLM]" not in text


@pytest.mark.parametrize("skill", SKILLS)
def test_skill_names_no_prefix_when_the_setting_is_empty(skill: str) -> None:
    text = substitute_variables(
        (PROMPTS / skill).read_text(encoding="utf-8"), {"AGENT": AGENT}
    )

    assert "[LLM]" not in text


def test_watch_skips_comments_with_the_configured_prefix() -> None:
    _configure("[bot] ")

    assert is_expected({"user": HUMAN, "body": "[bot] note"}, "o", None)
    assert not is_expected({"user": HUMAN, "body": "[LLM] note"}, "o", None)


def test_watch_skips_no_comment_when_the_setting_is_empty() -> None:
    assert not is_expected({"user": HUMAN, "body": "[LLM] note"}, "o", None)
    assert not is_expected({"user": HUMAN, "body": "note"}, "o", None)
