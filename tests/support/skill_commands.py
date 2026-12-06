"""Keep installs from running the skill commands found on the host PATH."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def no_detected_skill_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    """Detect no skill commands unless a test opts in."""
    monkeypatch.setattr("llm_prompts.tools.skills.commands._DETECTED", {})
