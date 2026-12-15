"""Tests for the in-process hook runner."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from support.hooks.agent_call import hook_call

if TYPE_CHECKING:
    import pytest


def test_a_hook_run_leaves_the_logger_level_as_it_was(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(logging.root, "level", logging.WARNING)
    logger = logging.getLogger("llm_prompts.hooks.reinstall")

    hook_call({}, {})

    assert logger.getEffectiveLevel() == logging.WARNING
