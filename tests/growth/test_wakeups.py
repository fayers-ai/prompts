"""Tests for the CI-failure wake-up measurement."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from llm_prompts.size.growth.wakeups import report, wakeups

if TYPE_CHECKING:
    from pathlib import Path


def _msg(stamp: str, **message: object) -> dict[str, object]:
    return {"timestamp": f"2026-12-15T10:00:{stamp}Z", "message": message}


def _session(path: Path) -> Path:
    call = [{"type": "toolCall", "name": "fork_resume", "arguments": {}}]
    entries = [
        _msg("00", role="toolResult", content=[{"type": "text", "text": "ci=fail"}]),
        _msg("10", role="assistant", content=[{"type": "text", "text": "look"}]),
        _msg("20", role="assistant", content=call),
        _msg("30", role="toolResult", content=[{"type": "text", "text": "ci=pass"}]),
    ]
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return path


def test_counts_turns_and_seconds(tmp_path: Path) -> None:
    (found,) = wakeups(_session(tmp_path / "s.jsonl"))
    assert (found.turns, found.seconds) == (2, 20.0)


def test_report_expands_directory(tmp_path: Path) -> None:
    _session(tmp_path / "s.jsonl")
    assert "| Lead turns | 2 | 2.0 | 2 |" in report([tmp_path])


def test_report_without_wakeups(tmp_path: Path) -> None:
    (tmp_path / "e.jsonl").write_text("{}\n", encoding="utf-8")
    assert report([tmp_path]).startswith("No CI-failure wake-ups")
