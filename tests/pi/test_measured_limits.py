"""Tests for keeping the measured fork cutoffs across an install."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from llm_prompts.install import _write_pi_fork_limits

if TYPE_CHECKING:
    from pathlib import Path


def test_install_keeps_measured_in_forks_json(tmp_path: Path) -> None:
    agents = tmp_path / "agent" / "agents"
    agents.mkdir(parents=True)
    forks = tmp_path / "agent" / "pi-context" / "forks.json"
    forks.parent.mkdir()
    measured = {"p/m": {"explore": {"cutoff": 9000, "calls": 7}}}
    forks.write_text(json.dumps({"measured": measured, "stale": 1}))

    _write_pi_fork_limits(agents)

    written = json.loads(forks.read_text())
    assert written["measured"] == measured
    assert "stale" not in written


def test_install_writes_no_measured_key_without_one(tmp_path: Path) -> None:
    agents = tmp_path / "agent" / "agents"
    agents.mkdir(parents=True)

    forks = _write_pi_fork_limits(agents)

    assert "measured" not in json.loads(forks.read_text())
