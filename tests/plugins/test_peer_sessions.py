"""Tests for the peer sessions startup block."""

from __future__ import annotations

import json
import subprocess
import time
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts.hooks.peer_sessions import PeerSessionsBlock

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

_HC_LS = {
    "terminals": [
        {
            "address": "t1",
            "agent": Pi.name,
            "cwd": "/repo/a",
            "state": "live",
            "status": "working",
            "where": "a / 1",
        },
        {
            "address": "t2",
            "agent": "claude",
            "cwd": "/repo/b",
            "state": "live",
            "status": "idle",
            "where": "b / 1",
        },
        {"address": "t3", "agent": "zsh", "cwd": "/home", "state": "live"},
        {"address": "t4", "agent": "pi", "cwd": "/repo/c", "state": "finished"},
    ]
}
_HERDR_LIST = {
    "id": "cli:agent:list",
    "result": {
        "type": "agent_list",
        "agents": [
            {"pane_id": "w1:p1", "agent": "pi", "agent_status": "idle", "cwd": "/x"},
            {
                "pane_id": "w1:p2",
                "name": "reviewer",
                "agent": "codex",
                "agent_status": "blocked",
                "cwd": "/y",
            },
        ],
    },
}


def _fake_run(
    outputs: dict[str, object],
) -> Callable[..., subprocess.CompletedProcess[str]]:
    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        key = next((k for k in (" ".join(command), command[0]) if k in outputs), None)
        if key is None:
            raise FileNotFoundError(command[0])
        return subprocess.CompletedProcess(command, 0, json.dumps(outputs[key]))

    return run


def _body(monkeypatch: pytest.MonkeyPatch, outputs: dict[str, object]) -> str:
    monkeypatch.setattr(subprocess, "run", _fake_run(outputs))
    (block,) = PeerSessionsBlock().startup_blocks([])
    return block.body(None)


class TestPeerSessionsBlock:
    def test_outside_herdr_there_is_no_block(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("HERDR_ENV", raising=False)
        monkeypatch.delenv("HC_TERMINAL_ID", raising=False)

        assert PeerSessionsBlock().startup_blocks([]) == []

    def test_hc_lists_other_live_agents_only(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("HERDR_ENV", raising=False)
        monkeypatch.setenv("HC_TERMINAL_ID", "t1")

        body = _body(monkeypatch, {"hc": _HC_LS})

        assert body == (
            "Herdr app terminals (`hc ls`):\n"
            "terminal | agent | status | cwd | where\n"
            "t2 | claude | idle | /repo/b | b / 1"
        )

    def test_hc_shows_the_agents_foreground_cwd(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("HERDR_ENV", raising=False)
        monkeypatch.setenv("HC_TERMINAL_ID", "t1")
        get = {"cwd": "/repo/b", "foreground": {"name": "claude", "cwd": "/moved"}}

        body = _body(monkeypatch, {"hc ls --json": _HC_LS, "hc get t2 --json": get})

        assert body.splitlines()[-1] == "t2 | claude | idle | /moved | b / 1"

    def test_hc_falls_back_to_the_launch_cwd_when_hc_get_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("HERDR_ENV", raising=False)
        monkeypatch.setenv("HC_TERMINAL_ID", "t1")

        body = _body(monkeypatch, {"hc ls --json": _HC_LS})

        assert body.splitlines()[-1] == "t2 | claude | idle | /repo/b | b / 1"

    def test_herdr_lists_other_panes_by_name(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HERDR_ENV", "1")
        monkeypatch.setenv("HERDR_PANE_ID", "w1:p1")
        monkeypatch.delenv("HC_TERMINAL_ID", raising=False)

        body = _body(monkeypatch, {"herdr": _HERDR_LIST})

        assert body == (
            "Herdr panes (`herdr agent list`):\n"
            "pane | name | agent | status | cwd\n"
            "w1:p2 | reviewer | codex | blocked | /y"
        )

    def test_a_failing_command_is_reported_as_unavailable(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("HERDR_ENV", raising=False)
        monkeypatch.setenv("HC_TERMINAL_ID", "t1")

        assert (
            _body(monkeypatch, {})
            == "Herdr app terminals (`hc ls`): unavailable, the command failed."
        )

    def test_a_newline_in_a_field_cannot_forge_a_row(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("HERDR_ENV", raising=False)
        monkeypatch.setenv("HC_TERMINAL_ID", "t1")
        forged = {
            "terminals": [
                {
                    "address": "t2",
                    "agent": "pi",
                    "state": "live",
                    "status": "idle",
                    "cwd": "/a\nt9 | pi",
                    "where": None,
                }
            ]
        }

        body = _body(monkeypatch, {"hc": forged})

        assert body.splitlines()[-1] == "t2 | pi | idle | /a t9   pi | ?"


class TestNewMainSessionNote:
    def test_older_main_session_is_told_once_and_delegates_are_not(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
        monkeypatch.delenv("PI_CONTEXT_CHILD", raising=False)
        old, new = PeerSessionsBlock(), PeerSessionsBlock()
        old.on_hook("TaskStart", task_id="old")
        assert old.on_hook("PostToolUse", task_id="old") is None
        monkeypatch.setenv("HERDR_PANE_ID", "w1:p9")
        time.sleep(0.01)
        new.on_hook("TaskStart", task_id="new")
        new.on_hook("TaskStart", task_id="kid", agent_type="worker")
        result = old.on_hook("PostToolUse", task_id="old")
        assert result is not None
        assert len(result.notes) == 1
        assert "w1:p9" in result.notes[0]
        assert old.on_hook("PostToolUse", task_id="old") is None
        assert new.on_hook("PostToolUse", task_id="new") is None
