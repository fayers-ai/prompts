"""Tests for the headless-run startup block."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.hooks.headless_block import HeadlessBlock

if TYPE_CHECKING:
    import pytest


def test_a_claude_code_headless_run_gets_the_headless_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")

    (block,) = HeadlessBlock().startup_blocks([])

    assert "MUST pick that default" in block.body(None)


def test_an_interactive_claude_code_run_gets_no_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")

    assert HeadlessBlock().startup_blocks([]) == []
