"""Tests for the walk-forward backtest of the ETA table."""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest

from llm_prompts.cli import main
from llm_prompts.eta import backtest
from llm_prompts.eta.table import actuals_file

if TYPE_CHECKING:
    from pathlib import Path

DAY = 86_400_000
START = 1_800_000_000_000 // DAY * DAY
TOKENS = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}


def _row(
    day: int, i: int, minutes: float, *, estimate: float | None = None, turns: int = 10
) -> dict[str, Any]:
    return {
        "ts": START + day * DAY + 3_600_000 + i,
        "run": f"{day}-{i}",
        "key": {"type": "t", "typeSource": "work", "role": "r", "agent": None},
        "outcome": "done",
        "turns": turns,
        "tokens": TOKENS,
        "wallMs": int(minutes * 60_000),
        "estimate": estimate,
    }


def _history(minutes: float = 10) -> list[dict[str, Any]]:
    return [_row(0, i, minutes) for i in range(5)]


def test_metrics_on_known_pairs() -> None:
    pairs: list[backtest.Pair] = [
        (10, 20, 10),
        (12, 12, 10),
        (25, 25, 10),
        (4, 4, 10),
        (None, None, 10),
    ]
    got = backtest.metrics(pairs)
    assert got["n"] == 5
    assert got["coverage"] == 0.8
    assert got["within"] == 0.5
    assert got["off"] == 0.5
    assert got["medianLogError"] == pytest.approx((math.log(1.2) + math.log(2.5)) / 2)


def test_a_day_is_scored_on_a_table_built_before_it() -> None:
    rows = [*_history(10), *(_row(1, i, 30) for i in range(5))]
    result = backtest.run(rows)
    start = result["start"]
    assert start["old"]["all"]["n"] == 10
    assert start["old"]["all"]["within"] == 0
    assert start["new"]["all"]["medianLogError"] == pytest.approx(math.log(3))


def test_the_first_day_has_nothing_to_train_on() -> None:
    result = backtest.run(_history())
    assert result["start"]["old"]["all"]["coverage"] == 0
    assert result["start"]["new"]["all"]["n"] == 5


def test_a_day_is_not_trained_on_its_own_rows() -> None:
    rows = [*_history(10), *(_row(1, i, 1000) for i in range(6))]
    got = backtest.run(rows)["start"]["new"]["all"]
    assert got["n"] == 11
    assert got["off"] == pytest.approx(6 / 6)


def test_the_walk_trains_on_rows_that_ended_before_a_batch_started() -> None:
    early = [_row(0, i, 1) for i in range(5)]
    late = [{**_row(0, i, 1), "ts": START + 5 * 3_600_000 + i} for i in range(5)]
    long_run = {**_row(0, 9, 600), "ts": START + 20 * 3_600_000}
    walked = list(backtest.walk([*late, long_run, *early]))
    assert [len(batch) for batch, _ in walked] == [5, 5, 1]
    for batch, train in walked:
        first = min(r["ts"] - r["wallMs"] for r in batch)
        assert all(r["ts"] < first for r in train)
    assert [len(train) for _, train in walked] == [0, 5, 10]


def test_the_recorded_estimate_is_scored() -> None:
    rows = [*_history(), *(_row(1, i, 10, estimate=10) for i in range(4))]
    rows.append(_row(1, 9, 10))
    got = backtest.run(rows)["start"]["recorded"]["all"]
    assert got["n"] == 10
    assert got["coverage"] == 0.4
    assert got["within"] == 1


def test_the_old_estimator_gives_no_live_estimate_past_the_start_p80() -> None:
    rows = [*_history(10), *(_row(1, i, 100) for i in range(3))]
    live = backtest.run(rows)["live"]
    assert live["old"]["all"]["coverage"] < 1
    assert live["new"]["all"]["n"] == live["old"]["all"]["n"]


def test_roles_are_scored_apart() -> None:
    result = backtest.run([*_history(), *(_row(1, i, 10) for i in range(2))])
    assert set(result["start"]["old"]) == {"all", "r"}


def test_the_cli_prints_the_old_new_and_recorded_estimators(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    actuals_file().parent.mkdir(parents=True)
    rows = [*_history(), *(_row(1, i, 10, estimate=9) for i in range(3))]
    actuals_file().write_text("".join(json.dumps(r) + "\n" for r in rows))
    with patch("sys.argv", ["llm-prompts", "eta", "backtest"]):
        main()
    out = capsys.readouterr().out
    assert all(name in out for name in ("old", "new", "recorded", "owner"))
    with patch("sys.argv", ["llm-prompts", "eta", "backtest", "--json"]):
        main()
    assert json.loads(capsys.readouterr().out)["start"]["new"]["all"]["n"] == 8


def test_p80_coverage_scores_the_p80_not_the_p50() -> None:
    history = [_row(0, i, m) for i, m in enumerate((10, 10, 10, 20, 20))]
    batch = [*(_row(1, i, 15) for i in range(4)), _row(1, 4, 20)]
    result = backtest.run([*history, *batch])
    for point, estimator in (("start", "new"), ("start", "old"), ("live", "new")):
        assert result[point][estimator]["all"]["p80Covered"] == 1.0, (point, estimator)
