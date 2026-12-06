"""Tests for the command skill refresh at session start."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from llm_prompts.hooks.reinstall import AutoReinstallPlugin

if TYPE_CHECKING:
    import pytest


def test_no_update_check_flag_still_refreshes_command_skills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_PROMPTS_NO_UPDATE_CHECK", "1")
    with patch(
        "llm_prompts.tools.skills.commands.refresh_command_skills", return_value=None
    ) as refresh:
        assert AutoReinstallPlugin()._on_task_start("", "") is None
    refresh.assert_called_once_with()
