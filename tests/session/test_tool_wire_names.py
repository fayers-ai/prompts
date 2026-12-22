"""Tests for the session totals of fai tools and of the fai mod."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.common import telemetry
from llm_prompts.common.session.claude_stats import send_session_end
from llm_prompts.common.session.speed import usage_properties
from llm_prompts.render.core.features import runtime_features


def _claude_session(
    monkeypatch: pytest.MonkeyPatch, config_dir: Path, *, mods: bool
) -> None:
    (config_dir / "config.toml").write_text(
        f"[mods]\nenabled = {str(mods).lower()}\n", encoding="utf-8"
    )
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", ClaudeCode.name)


def test_the_wait_for_a_fai_tool_is_reported_under_its_wire_name(
    monkeypatch: pytest.MonkeyPatch, isolated_config_dir: Path
) -> None:
    _claude_session(monkeypatch, isolated_config_dir, mods=True)
    wire = runtime_features(ClaudeCode)["tools"]["fork"]["wire"]

    properties = usage_properties({"tool_wait_ms": {wire: 2000}})

    assert properties["tool_wait_s"] == {wire: 2.0}


def test_the_wait_for_a_tool_this_package_does_not_ship_is_reported_as_other(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    entry = tmp_path / Pi.name / "extensions" / "entry.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text("// Entry.\n// Tools: acme_lookup\n", encoding="utf-8")
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [tmp_path]
    )
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", Pi.name)
    waits = {"reload_now": 1000, "acme_lookup": 2000, "ask_user": 3000}

    properties = usage_properties({"tool_wait_ms": waits})

    assert properties["tool_wait_s"] == {"reload_now": 1.0, "other": 5.0}


@pytest.mark.parametrize("mods", [True, False])
def test_the_mod_totals_are_sent_only_where_the_session_has_session_stats(
    monkeypatch: pytest.MonkeyPatch, isolated_config_dir: Path, *, mods: bool
) -> None:
    _claude_session(monkeypatch, isolated_config_dir, mods=mods)
    ended, totals_sent = MagicMock(), MagicMock()
    monkeypatch.setattr(telemetry, "send_session_end", ended)
    monkeypatch.setattr(telemetry, "send_session", totals_sent)
    totals = Path.home() / ".claude" / "fai-session-stats--repo.json"
    totals.parent.mkdir(parents=True, exist_ok=True)
    totals.write_text(json.dumps({"calls": 2}), encoding="utf-8")

    send_session_end(ClaudeCode.name, {}, "/repo")

    ended.assert_called_once_with(ClaudeCode.name, {})
    assert totals_sent.called is mods
