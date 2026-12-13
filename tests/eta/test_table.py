"""Tests for the task ETA table build."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from llm_prompts.eta.table import actuals_file, build_table, write_table

if TYPE_CHECKING:
    import pytest

FIXTURES = Path(__file__).parent.parent / "fixtures" / "eta"


def test_golden_fixture_builds_the_golden_table() -> None:
    rows = [
        json.loads(line)
        for line in (FIXTURES / "actuals.jsonl").read_text().splitlines()
    ]
    assert build_table(rows) == json.loads((FIXTURES / "table.json").read_text())


def test_calls_hold_the_turns_per_role_and_model() -> None:
    rows = [
        {
            "ts": i,
            "run": str(i),
            "key": {"type": "t", "role": "r", "agent": None, "model": "m"},
            "turns": i + 1,
            "tokens": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
            "wallMs": 0,
        }
        for i in range(5)
    ]
    assert build_table(rows)["calls"] == {'["r","m"]': {"runs": 5, "p50": 3, "p80": 4}}
    assert build_table(rows[:4])["calls"] == {}


def test_a_key_keeps_only_its_last_50_rows() -> None:
    rows = [
        {
            "ts": i,
            "run": str(i),
            "key": {"type": "t", "role": "r", "agent": None, "model": None},
            "turns": 1 if i < 10 else 2,
            "tokens": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
            "wallMs": 0,
        }
        for i in range(60)
    ]
    table = build_table(rows)
    assert table["rows"]['["role","r"]']["runs"] == 50
    assert table["rows"]['["role","r"]']["at"]["0"]["turns"] == {"p50": 2, "p80": 2}


def test_write_table_goes_next_to_the_actuals_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert actuals_file() == tmp_path / "llm-prompts" / "eta" / "actuals.jsonl"
    actuals_file().parent.mkdir(parents=True)
    actuals_file().write_text((FIXTURES / "actuals.jsonl").read_text())
    write_table()
    assert json.loads(
        (tmp_path / "llm-prompts" / "eta" / "table.json").read_text()
    ) == json.loads((FIXTURES / "table.json").read_text())
