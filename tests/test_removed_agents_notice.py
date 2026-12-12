"""Tests for the removed-agents session-start notice."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest

from llm_prompts.hooks.removed_agents_notice import RemovedAgentsNotice
from llm_prompts.render.manifest import write_manifest


@pytest.fixture(autouse=True)
def claude_code_protocol() -> Iterator[None]:
    """Run the plugin under Claude Code, which has a direct-to-user channel."""
    with patch(
        "llm_prompts.hooks.removed_agents_notice.user_channel", return_value=True
    ):
        yield


@pytest.fixture(autouse=True)
def manifest_path(tmp_path: Path) -> Iterator[Path]:
    """Redirect the manifest to a temp file for the duration of a test."""
    path = tmp_path / "installed.json"
    with patch("llm_prompts.render.manifest.manifest_path", return_value=path):
        yield path


class TestRemovedAgentsNotice:
    def test_names_the_uninstall_command_for_each_managed_removed_agent(self) -> None:
        write_manifest("cline", [])
        write_manifest("copilot", [])
        write_manifest("pi", [])

        result = RemovedAgentsNotice().on_hook("TaskStart", agent_type="")

        assert result is not None
        (user_note,) = result.user_notes
        note = user_note.user_text
        assert "llm-prompts uninstall cline" in note
        assert "llm-prompts uninstall copilot" in note
        assert "uninstall pi" not in note

    def test_says_what_it_means_and_leaves_the_model_context_alone(self) -> None:
        write_manifest("cline", [])

        result = RemovedAgentsNotice().on_hook("TaskStart", agent_type="")

        assert result is not None
        assert result.notes == []
        (user_note,) = result.user_notes
        assert "no longer supported" in user_note.user_text
        assert "Run each command" in user_note.user_text

    def test_is_silent_when_no_removed_agent_is_managed(self) -> None:
        write_manifest("pi", [])

        assert RemovedAgentsNotice().on_hook("TaskStart", agent_type="") is None

    def test_is_silent_inside_a_subagent(self) -> None:
        write_manifest("cline", [])

        assert RemovedAgentsNotice().on_hook("TaskStart", agent_type="worker") is None
