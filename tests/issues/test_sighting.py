"""Tests for `fai-prompts issue report`."""

from __future__ import annotations

import argparse
from unittest import mock

import pytest

from llm_prompts import telemetry_core
from llm_prompts.issues import cli


def _args(**over: object) -> argparse.Namespace:
    base = {
        "issue_command": "report",
        "repo": "fayers-ai/prompts",
        "component": "guards",
        "flag": ["Costly", "Stops sessions"],
    }
    return argparse.Namespace(**{**base, **over})


def test_sends_event_with_hash_of_top_kind() -> None:
    with (
        mock.patch.object(telemetry_core, "active_install_id", return_value="i"),
        mock.patch.object(telemetry_core, "send") as send,
    ):
        assert cli.run_issue(_args()) == 0
    event = send.call_args.args[0]
    assert event["event"] == "issue_sighting"
    assert event["properties"]["hash"] == cli.sighting_hash(
        "fayers-ai/prompts", "guards", "Stops sessions"
    )


def test_off_when_telemetry_off() -> None:
    with (
        mock.patch.object(telemetry_core, "active_install_id", return_value=None),
        mock.patch.object(telemetry_core, "send") as send,
    ):
        assert cli.run_issue(_args()) == 0
    send.assert_not_called()


@pytest.mark.parametrize(
    "over", [{"repo": "someone/else"}, {"flag": ["Every session"]}]
)
def test_rejects_bad_input(over: dict[str, object]) -> None:
    with mock.patch.object(telemetry_core, "send") as send:
        assert cli.run_issue(_args(**over)) == 1
    send.assert_not_called()
