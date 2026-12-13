"""Tests for the actuals row that Claude Code records when a subagent stops."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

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
    assert popen.call_args.args[0][1:4] == ["eta", "build", "--finished"]
    assert json.loads(popen.call_args.args[0][4]) == rows[0]
    assert popen.call_args.kwargs["start_new_session"]
