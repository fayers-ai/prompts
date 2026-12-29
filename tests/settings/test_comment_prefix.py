"""The agent comment prefix comes from `work.comment_prefix`, not a literal."""

from __future__ import annotations

from llm_prompts.tools.setup import config_path
from llm_prompts.watch.sources.github_triage import is_expected

HUMAN = {"login": "h", "type": "User"}


def _configure(prefix: str) -> None:
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text(f'[work]\ncomment_prefix = "{prefix}"\n', encoding="utf-8")


def test_watch_skips_comments_with_the_configured_prefix() -> None:
    _configure("[bot] ")

    assert is_expected({"user": HUMAN, "body": "[bot] note"}, "o", None)
    assert not is_expected({"user": HUMAN, "body": "[LLM] note"}, "o", None)


def test_watch_skips_no_comment_when_the_setting_is_empty() -> None:
    assert not is_expected({"user": HUMAN, "body": "[LLM] note"}, "o", None)
    assert not is_expected({"user": HUMAN, "body": "note"}, "o", None)
