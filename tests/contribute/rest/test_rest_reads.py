"""Tests that the push guard's draft check uses the REST API, not the GraphQL budget."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from support.contribute_patch import set_contribute

from llm_prompts.github.contribute import _pr_view

if TYPE_CHECKING:
    import pytest


def test_pr_view_is_draft_uses_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    set_contribute(monkeypatch, "_gh_json", lambda *_a, **_k: {"draft": True})
    set_contribute(monkeypatch, "_gh_repo_name", lambda _repo: "o/n")
    set_contribute(monkeypatch, "_gh_installed", lambda: True)
    assert _pr_view(Path(), 7, "isDraft") == {"isDraft": True}
