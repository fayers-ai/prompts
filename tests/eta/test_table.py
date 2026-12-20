"""Tests for the task ETA table build."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from llm_prompts.eta.table import (
    actuals_file,
    build_table,
    estimate,
    read_actuals,
    write_table,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "eta"


def test_golden_fixture_builds_the_golden_table() -> None:
    rows = [
        json.loads(line)
        for line in (FIXTURES / "actuals.jsonl").read_text().splitlines()
    ]
    assert build_table(rows, legacy=True) == json.loads(
        (FIXTURES / "table.json").read_text()
    )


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
    ) == build_table(read_actuals())


def test_read_actuals_keeps_a_run_once_and_drops_epoch_wide_and_negative_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    now = 1_800_000_000_000
    rows = [
        {"run": "a", "ts": now, "wallMs": 10},
        {"run": "a", "ts": now, "wallMs": 99},
        {"run": "b", "ts": now, "wallMs": now - 1},
        {"run": "c", "ts": now, "wallMs": -5},
    ]
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    actuals_file().parent.mkdir(parents=True)
    actuals_file().write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert [row["wallMs"] for row in read_actuals()] == [10]


def test_read_actuals_merges_task_chars_from_the_sidecar(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    now = 1_800_000_000_000
    rows = [
        {"run": "a", "ts": now, "wallMs": 10},
        {"run": "b", "ts": now, "wallMs": 10, "taskChars": 7},
    ]
    sidecar = [
        {"run": "a", "taskChars": 300},
        {"run": "b", "taskChars": 999},
        {"run": "gone", "taskChars": 5},
    ]
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    actuals_file().parent.mkdir(parents=True)
    actuals_file().write_text("".join(json.dumps(row) + "\n" for row in rows))
    actuals_file().with_name("task-chars.jsonl").write_text(
        "".join(json.dumps(line) + "\n" for line in sidecar)
    )
    assert [row.get("taskChars") for row in read_actuals()] == [300, 7]


TOKENS = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}


def _run(i: int, wall_min: float, turns: int = 10, **extra: object) -> dict[str, Any]:
    key = {"type": "t", "role": "r", "agent": None, "model": "m"}
    return {
        "ts": i,
        "run": str(i),
        "key": extra.pop("key", key),
        "turns": turns,
        "tokens": TOKENS,
        "wallMs": wall_min * 60000,
        **extra,
    }


ROLE = '["role","r"]'
KEY = '["key","t","r",null,"m"]'


def test_a_new_table_lists_the_minute_checkpoints() -> None:
    table = build_table([_run(i, 4) for i in range(5)])
    assert table["minuteCheckpoints"] == [1, 2, 4, 8, 16, 32, 64, 128, 256]
    assert "minuteCheckpoints" not in build_table([], legacy=True)


def test_after_holds_the_remaining_of_the_runs_still_running() -> None:
    rows = [_run(i, 10 + i) for i in range(5)]
    after = build_table(rows)["rows"][ROLE]["after"]
    assert after["8"]["minutes"] == {"p50": 4, "p80": 5}
    assert after["8"]["turns"]["p50"] == round(10 * (1 - 8 / 12), 2)
    assert "16" not in after


def test_legacy_rows_have_no_after_chars_or_slope() -> None:
    rows = [_run(i, 10, taskChars=100 + i) for i in range(5)]
    table = build_table(rows, legacy=True)
    assert "after" not in table["rows"][ROLE]
    assert "chars" not in table["rows"][ROLE]
    assert "sizeSlope" not in table


def test_a_small_key_shrinks_between_its_raw_value_and_its_parent() -> None:
    other = {"type": "t", "role": "r", "agent": None, "model": "o"}
    rows = [_run(i, 10, key=other) for i in range(5)] + [_run(9, 20)]
    table = build_table(rows)
    assert table["rows"][ROLE]["at"]["0"]["minutes"]["p50"] == 10
    shrunk = table["rows"][KEY]["at"]["0"]["minutes"]["p50"]
    model = round(math.exp((math.log(20) + 5 * math.log(10)) / 6), 2)
    assert table["rows"]['["model","t","r","m"]']["at"]["0"]["minutes"]["p50"] == model
    assert shrunk == round(math.exp((math.log(20) + 5 * math.log(model)) / 6), 2)
    assert 10 < shrunk < 20


def test_a_role_still_needs_the_minimum_runs() -> None:
    table = build_table([_run(i, 4) for i in range(4)])
    assert table["rows"] == {}


def test_chars_is_the_median_of_the_rows_that_have_it() -> None:
    rows = [_run(i, 4, taskChars=c) for i, c in enumerate((10, 30, 20))]
    rows += [_run(i, 4) for i in range(3, 6)]
    assert build_table(rows)["rows"][ROLE]["chars"] == 20
    assert "chars" not in build_table([_run(i, 4) for i in range(5)])["rows"][ROLE]


def _sized(wall: object) -> list[dict[str, Any]]:
    return [
        _run(i, wall(c), taskChars=c)  # type: ignore[operator]
        for i, c in enumerate((100, 200, 400, 800, 1600, 3200, 6400, 12800))
    ]


def test_size_slope_is_near_one_for_wall_time_proportional_to_chars() -> None:
    slope = build_table(_sized(lambda c: c / 100))["sizeSlope"]["r"]
    assert 0.55 < slope <= 1
    assert slope == round(8 / 13, 4)


def test_size_slope_is_zero_for_constant_wall_time() -> None:
    assert build_table(_sized(lambda _: 5))["sizeSlope"]["r"] == 0


def test_size_slope_is_clamped_to_one() -> None:
    assert build_table(_sized(lambda c: c**2 / 1000))["sizeSlope"]["r"] <= 1


def test_size_slope_is_clamped_to_zero() -> None:
    assert build_table(_sized(lambda c: 100000 / c))["sizeSlope"]["r"] == 0


def test_there_is_no_size_slope_without_enough_sized_rows() -> None:
    rows = [_run(i, 4, taskChars=100 + i) for i in range(4)]
    rows += [_run(i, 4) for i in range(4, 9)]
    assert "sizeSlope" not in build_table(rows)


def test_estimate_matches_the_lookup_cases() -> None:
    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "lookup-cases.json").read_text()
    )
    for case in fixture["cases"]:
        got = estimate(
            fixture["table"],
            case["key"],
            chars=case.get("chars"),
            turns=case["turns"],
            elapsed=case.get("elapsedMinutes"),
        )
        assert got == pytest.approx(case["minutes"]), case
        got80 = estimate(
            fixture["table"],
            case["key"],
            chars=case.get("chars"),
            turns=case["turns"],
            elapsed=case.get("elapsedMinutes"),
            quantile="p80",
        )
        assert got80 == pytest.approx(case["p80"]), case
