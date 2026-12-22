from __future__ import annotations

import json
import logging
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

from cline_hooks.core.hook.models import (
    HookInputStop,
    HookInputSubagentStart,
    HookInputUserPromptSubmit,
    StopFields,
    UserPromptSubmitFields,
)
from cline_hooks.core.protocol import set_protocol
from cline_hooks.frontends.claude_code import ClaudeCodeProtocol
from cline_hooks.handlers.hooks.stop import handle_stop
from cline_hooks.handlers.hooks.task_lifecycle import handle_subagent_start
from cline_hooks.handlers.hooks.user_prompt import handle_user_prompt_submit
from cline_hooks.state.track import finished
from cline_hooks.state.track.finished import live_keys, mark_finished, mark_started
from nudge_support import CanonicalProtocol
import pytest

from llm_prompts.guards.nudges.nudges import NudgesPlugin

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_LOGGER = logging.getLogger("test")
_SILENT_SECONDS = 31 * 60


def _stop(task_id: str = "task-1") -> list[str]:
    set_protocol(ClaudeCodeProtocol())
    result = NudgesPlugin().on_hook("Stop", logger=_LOGGER, task_id=task_id)
    return [
        note
        for note in ([] if result is None else result.notes)
        if "DELEGATES STOPPED" in note
    ]


def test_a_delegate_that_finishes_cleanly_while_the_lead_waits_does_not_nudge() -> None:
    mark_started("task-1:agent-1")
    mark_started("task-1:agent-2")
    assert _stop() == []
    mark_finished("task-1:agent-1")
    mark_finished("task-1:agent-2")
    assert _stop() == []


def test_a_delegate_that_goes_silent_while_the_lead_waits_nudges_the_lead_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mark_started("task-1:agent-1")
    mark_started("task-1:agent-2")
    assert _stop() == []
    mark_finished("task-1:agent-1")
    later = time.time() + _SILENT_SECONDS
    monkeypatch.setattr(finished, "time", SimpleNamespace(time=lambda: later))
    notes = _stop()
    assert len(notes) == 1
    assert "end the turn with no text" in notes[0]
    assert _stop() == []


def test_delegates_that_finish_within_the_leads_turn_do_not_nudge() -> None:
    mark_started("task-1:agent-1")
    mark_finished("task-1:agent-1")
    assert _stop() == []


class TestTeammateLiveness:
    @staticmethod
    def _teammate(tmp_path: Path, hook_name: str, **extra: object) -> object:
        team_dir = tmp_path / "teams" / "session-lead01"
        team_dir.mkdir(parents=True, exist_ok=True)
        (team_dir / "config.json").write_text(
            json.dumps({"leadSessionId": "lead-1"}), encoding="utf-8"
        )
        transcript = tmp_path / "t.jsonl"
        entry = {"type": "user", "teamName": "session-lead01", "agentName": "probe"}
        transcript.write_text(json.dumps(entry) + "\n", encoding="utf-8")
        fields = {
            "taskId": "mate-1",
            "workspaceRoots": ["/workspace"],
            "hookName": hook_name,
        }
        return {**fields, "transcriptPath": str(transcript), **extra}

    @staticmethod
    def _fire(tmp_path: Path, hook: object, handler: Callable[..., None]) -> None:
        set_protocol(ClaudeCodeProtocol(cast("HookInputStop", hook).hookName))
        try:
            with (
                patch(
                    "cline_hooks.frontends.claude_code.transcript.home_dir",
                    return_value=tmp_path,
                ),
                patch("builtins.print"),
                pytest.raises(SystemExit),
            ):
                handler(hook)
        finally:
            set_protocol(CanonicalProtocol())

    def test_a_teammate_stop_finishes_it_and_its_next_prompt_revives_it(
        self, tmp_path: Path
    ) -> None:
        start = HookInputSubagentStart(**self._teammate(tmp_path, "SubagentStart"))  # type: ignore[arg-type]
        self._fire(tmp_path, start, handle_subagent_start)
        stop = HookInputStop(**self._teammate(tmp_path, "Stop", stop=StopFields()))  # type: ignore[arg-type]
        self._fire(tmp_path, stop, handle_stop)
        assert live_keys("lead-1") == set()
        prompt = HookInputUserPromptSubmit(
            **self._teammate(
                tmp_path,
                "UserPromptSubmit",
                userPromptSubmit=UserPromptSubmitFields(userMessage="go"),
            )  # type: ignore[arg-type]
        )
        self._fire(tmp_path, prompt, handle_user_prompt_submit)
        assert live_keys("lead-1") == {"lead-1:mate-1"}

    def test_a_teammate_stopping_while_the_lead_waits_does_not_nudge(
        self, tmp_path: Path
    ) -> None:
        start = HookInputSubagentStart(**self._teammate(tmp_path, "SubagentStart"))  # type: ignore[arg-type]
        self._fire(tmp_path, start, handle_subagent_start)
        assert _stop("lead-1") == []
        stop = HookInputStop(**self._teammate(tmp_path, "Stop", stop=StopFields()))  # type: ignore[arg-type]
        self._fire(tmp_path, stop, handle_stop)
        assert _stop("lead-1") == []
