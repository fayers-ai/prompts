"""Tests for the automatic update's failure record."""

from __future__ import annotations

from llm_prompts.tools import auto_update


def test_a_record_naming_the_setup_success_line_is_cleared_and_blocks_nothing() -> None:
    auto_update.record_failure("v1", "All tools installed successfully.")
    assert auto_update.failure("v1") is None
