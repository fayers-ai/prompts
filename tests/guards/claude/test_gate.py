"""The guards run in a shell that Claude Code started."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.guards.gate import guards_active

if TYPE_CHECKING:
    import pytest


def test_guards_run_in_a_claude_code_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLINE_HOOKS_FRONTEND", raising=False)
    monkeypatch.setenv("CLAUDECODE", "1")

    assert guards_active()
