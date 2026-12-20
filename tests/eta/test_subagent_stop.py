"""Tests for the actuals row that Claude Code records when a subagent stops."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from llm_prompts.cli import main
from llm_prompts.hooks.reinstall import AutoReinstallPlugin

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

PROGRESS = {
    "key": {
        "type": "fix",
        "typeSource": "branch",
        "role": "writer",
        "agent": None,
        "model": None,
    },
    "startedAt": 1_000_000,
    "turns": 7,
    "outcome": "done",
    "estimate": 12.5,
    "tokens": {"input": 10, "output": 20, "cacheRead": 30, "cacheWrite": 40},
}


def test_a_stopped_subagent_adds_a_row_and_rebuilds_the_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(
        "llm_prompts.eta.actuals.time", SimpleNamespace(time=lambda: 1_090.0)
    )
    popen = MagicMock()
    monkeypatch.setattr(subprocess, "Popen", popen)
    running = tmp_path / "llm-prompts" / "eta" / "running"
    running.mkdir(parents=True)
    (running / "a1.json").write_text(json.dumps(PROGRESS))

    result = AutoReinstallPlugin().on_hook("SubagentStop", task_id="t1", agent_id="a1")

    rows = [
        json.loads(line)
        for line in (tmp_path / "llm-prompts/eta/actuals.jsonl")
        .read_text()
        .splitlines()
    ]
    assert result is None
    assert rows == [
        {
            "ts": 1_090_000,
            "run": "a1",
            "key": PROGRESS["key"],
            "outcome": "done",
            "turns": 7,
            "tokens": PROGRESS["tokens"],
            "wallMs": 90_000,
            "estimate": 12.5,
        }
    ]
    assert list(running.iterdir()) == []
    with (
        patch("sys.argv", popen.call_args.args[0]),
        patch("llm_prompts.eta.table.write_table") as write_table,
    ):
        main()
    write_table.assert_called_once()
    assert popen.call_args.kwargs["start_new_session"]


def test_a_stopped_subagent_row_keeps_the_task_text_only_when_recording_it_is_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(subprocess, "Popen", MagicMock())
    running = tmp_path / "llm-prompts" / "eta" / "running"
    running.mkdir(parents=True)
    actuals = tmp_path / "llm-prompts/eta/actuals.jsonl"
    for recording in (False, True):
        monkeypatch.setattr(
            "llm_prompts.eta.actuals.configured", lambda _name, on=recording: on
        )
        (running / "a1.json").write_text(
            json.dumps({**PROGRESS, "task": "Fix it.", "taskChars": 420})
        )

        AutoReinstallPlugin().on_hook("SubagentStop", task_id="t1", agent_id="a1")

    off, on = (json.loads(line) for line in actuals.read_text().splitlines())
    assert (off.get("task"), off["taskChars"]) == (None, 420)
    assert (on["task"], on["taskChars"]) == ("Fix it.", 420)
