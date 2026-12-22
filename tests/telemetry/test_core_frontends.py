"""Tests that telemetry takes its frontend codes from the core frontend registry."""

from __future__ import annotations

from typing import TYPE_CHECKING

from conftest import spooled_events
from support.frontends import new_frontend

from llm_prompts import telemetry_core
from llm_prompts.common import telemetry

if TYPE_CHECKING:
    from unittest.mock import MagicMock

    import pytest


def test_a_newly_registered_frontend_is_reported_by_its_name(
    telemetry_popen: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PI_CONTEXT_CHILD", raising=False)
    frontend = new_frontend(monkeypatch)
    telemetry_core.save_opt_state()

    telemetry.send_session_start(frontend.name, "startup")

    [event] = spooled_events(telemetry_popen)
    assert event["properties"]["frontend"] == frontend.name
