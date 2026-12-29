"""A delegate is told by its hook call's agent id, never by a pi env var."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.hooks.update import notice

if TYPE_CHECKING:
    import pytest


def test_the_child_env_var_alone_does_not_mute_the_update_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PI_CONTEXT_CHILD", "1")

    assert not notice.is_subagent({})
