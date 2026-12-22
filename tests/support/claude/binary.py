"""Keep installs in tests from reading the host's Claude Code."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)  # ruff: ignore[pytest-fixture-autouse]
def no_claude_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Install as if Claude Code were not on PATH, so the mods plugin is skipped."""
    monkeypatch.setattr("llm_prompts.install._cli_version", lambda _frontend: None)
