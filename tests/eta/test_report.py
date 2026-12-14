"""Tests for `llm-prompts eta report`."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from unittest.mock import patch

from llm_prompts.cli import main
from llm_prompts.eta.table import actuals_file

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

BASE = 1767571200000  # Monday of 2026-W02
WEEK = 7 * 24 * 3600 * 1000


def _row(
    ts: int, type_: str, minutes: float, estimate: float | None, tokens: int
) -> dict[str, object]:
    return {
        "ts": BASE + ts,
        "run": str(ts),
        "key": {"type": type_, "typeSource": "work", "role": "r", "agent": None},
        "outcome": "done",
        "turns": 3,
        "tokens": {"input": tokens, "output": 0, "cacheRead": 0, "cacheWrite": 0},
        "wallMs": int(minutes * 60_000),
        "estimate": estimate,
    }


def _report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> str:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    actuals_file().parent.mkdir(parents=True)
    rows = [
        _row(0, "fix", 10, 10, 100),
        _row(1, "fix", 30, 10, 300),
        _row(2, "fix", 20, None, 200),
        _row(WEEK, "docs", 5, 10, 50),
    ]
    actuals_file().write_text("".join(json.dumps(row) + "\n" for row in rows))
    with patch("sys.argv", ["llm-prompts", "eta", "report"]):
        main()
    return capsys.readouterr().out


def test_report_shows_the_error_per_week_and_skips_rows_without_an_estimate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _report(tmp_path, monkeypatch, capsys).splitlines()
    assert out[:4] == [
        "week      runs  <0.5  0.5-0.8  0.8-1.25  1.25-2  >2",
        "2026-W02     2     0        0         1       0   1",
        "2026-W03     1     0        1         0       0   0",
        "",
    ]


def test_report_shows_the_median_tokens_and_minutes_per_type_with_every_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _report(tmp_path, monkeypatch, capsys).splitlines()
    assert out[4:] == [
        "type  runs  tokens  minutes",
        "docs     1      50      5.0",
        "fix      3     200     20.0",
    ]
