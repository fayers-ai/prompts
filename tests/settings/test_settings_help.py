"""Tests for the help text of settings that apply on more than one frontend."""

from __future__ import annotations

import re

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts import frontends
from llm_prompts.config.settings import SETTINGS


def _description(name: str) -> str:
    table, _, key = name.partition(".")
    return next(s.description for s in SETTINGS if (s.table, s.key) == (table, key))


def _frontend_words(description: str) -> set[str]:
    found = set()
    for name in frontends.names():
        frontend = frontends.get(name)
        for word in (frontend.name, frontend.display_name):
            if re.search(rf"\b{re.escape(word)}\b", description, re.IGNORECASE):
                found.add(word)
    return found


def test_the_local_review_help_names_no_frontend() -> None:
    description = _description("reviews.require_local_review")

    assert _frontend_words(description) == set()
    assert "contribute ready" in description


def test_the_work_settings_help_names_no_frontend() -> None:
    for name in ("work.max_in_flight", "work.own_repos"):
        assert _frontend_words(_description(name)) == set(), name


def test_the_compact_help_names_no_frontend_except_for_tokens() -> None:
    for name in ("session.compact_turns", "session.compact_minutes"):
        assert _frontend_words(_description(name)) == set(), name
    assert Pi.name in _frontend_words(_description("session.compact_tokens"))
