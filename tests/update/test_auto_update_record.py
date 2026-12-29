"""Tests for the automatic update's failure record."""

from __future__ import annotations

from llm_prompts.tools import auto_update


def test_a_record_naming_the_setup_success_line_is_cleared_and_blocks_nothing() -> None:
    auto_update.record_failure("v1", "All tools installed successfully.")
    assert auto_update.failure("v1") is None


def test_the_session_that_saw_the_update_start_hears_how_it_ended() -> None:
    import time

    from llm_prompts.hooks.reinstall import AutoReinstallPlugin
    from llm_prompts.tools import auto_update_result

    plugin = AutoReinstallPlugin()
    plugin._update_watch._since = time.time() - 1
    assert plugin.on_hook("PostToolUse", tool_name="read_file") is None

    auto_update_result.record(None, "9.9.9")
    result = plugin.on_hook("PostToolUse", tool_name="read_file")
    assert result is not None
    assert "finished" in result.notes[0]
    assert "9.9.9" in result.notes[0]
    assert "Start a new session" in result.notes[0]
    assert plugin.on_hook("PostToolUse", tool_name="read_file") is None


def test_a_failed_update_is_reported_with_its_reason() -> None:
    import time

    from llm_prompts.hooks.reinstall import AutoReinstallPlugin
    from llm_prompts.tools import auto_update_result

    plugin = AutoReinstallPlugin()
    plugin._update_watch._since = time.time() - 1
    auto_update_result.record("pull failed")
    result = plugin.on_hook("PostToolUse", tool_name="read_file")
    assert result is not None
    assert "failed: pull failed" in result.notes[0]
