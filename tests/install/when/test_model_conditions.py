"""Tests for the ``author-differs:`` form of ``load_when``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.pi import Pi
from fai_core.definitions.ai.model_providers.anthropic import Anthropic
import pytest
from support.frontends import new_frontend

from llm_prompts.install.when.conditions import resolve

if TYPE_CHECKING:
    from fai_core import Frontend

CWD = "cwd:~/somewhere"
DIFFERS_FROM_CODEX = f"author-differs:{Codex.name}"


@pytest.mark.parametrize(
    ("frontend", "holds"),
    [(ClaudeCode, True), (Pi, False), (Codex, False), (Kiro, True)],
)
def test_author_differs_holds_where_no_model_author_is_shared(
    frontend: type[Frontend], holds: bool
) -> None:
    assert resolve([DIFFERS_FROM_CODEX], frontend) == (holds, None)


def test_author_differs_follows_the_model_providers_of_a_new_frontend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    acme = new_frontend(monkeypatch)
    monkeypatch.setattr(acme, "model_providers", frozenset({Anthropic}))

    assert resolve([DIFFERS_FROM_CODEX], acme) == (True, None)


def test_an_any_with_a_failed_author_differs_leaves_the_session_member() -> None:
    assert resolve([f"any:{DIFFERS_FROM_CODEX}|{CWD}"], Pi) == (True, CWD)


@pytest.mark.parametrize("item", ["author-differs:", "author-differs:nosuch"])
def test_an_author_differs_item_with_no_known_frontend_is_rejected(item: str) -> None:
    with pytest.raises(ValueError, match=re.escape(item)):
        resolve([item], Pi)
