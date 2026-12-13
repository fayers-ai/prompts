"""Tests for the `task_finished` event of a finished fork's actuals row."""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

from conftest import run_capturing_exit, spooled_events
import pytest

from llm_prompts import cli
from llm_prompts.eta import telemetry as task_telemetry

if TYPE_CHECKING:
    from pathlib import Path

LEAK = "acme-secret-branch"
ROW: dict[str, Any] = {
    "ts": 1,
    "run": f"run-{LEAK}",
    "key": {
        "type": "fix",
        "typeSource": "branch",
        "role": "writer",
        "agent": None,
        "model": LEAK,
    },
    "outcome": "done",
    "turns": 42,
    "tokens": {"input": 1000, "output": 2000, "cacheRead": 300000, "cacheWrite": 5},
    "wallMs": 12 * 60_000,
    "estimate": 10,
}


def _fresh_record(isolated_config_dir: Path) -> None:
    record = {"install_id": "synthetic-id", "opted_out": False, "at": time.time()}
    (isolated_config_dir / "telemetry.json").write_text(json.dumps(record))


def _properties(popen: MagicMock) -> dict[str, Any]:
    [event] = spooled_events(popen)
    assert event["event"] == "task_finished"
    properties: dict[str, Any] = event["properties"]
    return properties


def test_a_finished_task_sends_its_key_fork_mode_and_bucketed_numbers(
    telemetry_popen: MagicMock, isolated_config_dir: Path
) -> None:
    _fresh_record(isolated_config_dir)

    task_telemetry.send_task_finished(ROW, "cold")

    properties = _properties(telemetry_popen)
    assert {
        k: properties[k]
        for k in (
            *("type", "type_source", "role", "agent", "fork_mode", "outcome"),
            *("turns", "tokens", "minutes", "estimate_error"),
        )
    } == {
        "type": "fix",
        "type_source": "branch",
        "role": "writer",
        "agent": "none",
        "fork_mode": "cold",
        "outcome": "done",
        "turns": "10-99",
        "tokens": "100000-999999",
        "minutes": "10-99",
        "estimate_error": "0.8-1.25",
    }


def test_a_task_with_free_text_in_every_field_sends_only_allowlisted_values(
    telemetry_popen: MagicMock, isolated_config_dir: Path
) -> None:
    _fresh_record(isolated_config_dir)
    key = {
        "type": f"{LEAK} fix the login",
        "typeSource": LEAK,
        "role": LEAK,
        "agent": LEAK,
        "model": LEAK,
    }

    task_telemetry.send_task_finished(
        {**ROW, "key": key, "outcome": LEAK, "estimate": None}, LEAK
    )

    properties = _properties(telemetry_popen)
    assert LEAK not in json.dumps(spooled_events(telemetry_popen))
    assert "login" not in json.dumps(spooled_events(telemetry_popen))
    assert {
        k: properties[k]
        for k in ("type", "type_source", "role", "agent", "fork_mode", "outcome")
    } == dict.fromkeys(
        ("type", "type_source", "role", "agent", "fork_mode", "outcome"), "other"
    ) | {"type": "unknown", "type_source": "none"}
    assert properties["estimate_error"] == "none"


@pytest.mark.parametrize(
    ("agent", "sent"), [("Explore", "Explore"), ("my-custom-agent", "other")]
)
def test_an_agent_name_fallback_type_counts_as_unknown_and_only_built_in_agents_pass(
    agent: str, sent: str, telemetry_popen: MagicMock, isolated_config_dir: Path
) -> None:
    _fresh_record(isolated_config_dir)
    key = {**ROW["key"], "type": agent, "typeSource": "role", "agent": agent}

    task_telemetry.send_task_finished({**ROW, "key": key}, None)

    properties = _properties(telemetry_popen)
    assert (properties["type"], properties["agent"]) == ("unknown", sent)


def test_a_finished_task_sends_nothing_when_telemetry_is_off(
    telemetry_popen: MagicMock,
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fresh_record(isolated_config_dir)
    monkeypatch.setenv("DO_NOT_TRACK", "1")

    task_telemetry.send_task_finished(ROW, "cold")

    assert not telemetry_popen.called


def test_the_eta_build_command_sends_the_finished_row_and_a_plain_build_sends_none(
    telemetry_popen: MagicMock,
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fresh_record(isolated_config_dir)
    monkeypatch.setenv("XDG_STATE_HOME", str(isolated_config_dir))
    sent = MagicMock()
    monkeypatch.setattr("llm_prompts.eta.telemetry.send_task_finished", sent)
    monkeypatch.setattr("llm_prompts.eta.table.write_table", lambda: "table")

    for argv in (
        ["eta", "build"],
        ["eta", "build", "--finished", json.dumps(ROW), "--fork-mode", "warm"],
    ):
        with patch("sys.argv", ["llm-prompts", *argv]):
            run_capturing_exit(cli.main)

    sent.assert_called_once_with(ROW, "warm")
