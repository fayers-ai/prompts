"""Tests for the lead-session context growth split."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from llm_prompts.size.growth.sources import split_session, summarise

if TYPE_CHECKING:
    from pathlib import Path


def _write(path: Path, entries: list[dict[str, object]]) -> Path:
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return path


def _entries() -> list[dict[str, object]]:
    return [
        {"type": "session", "id": "s"},
        {"type": "message", "message": {"role": "user", "content": "hi"}},
        {
            "type": "message",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "x" * 100}],
            },
        },
        {
            "type": "message",
            "message": {
                "role": "toolResult",
                "toolName": "codemode",
                "content": [{"type": "text", "text": "y" * 50}],
            },
        },
        {"type": "custom_message", "customType": "mcp-hints", "content": "z" * 30},
        {"type": "custom", "customType": "watcher-state", "data": {"big": "q" * 999}},
    ]


def test_split_counts_only_entries_sent_to_the_model(tmp_path: Path) -> None:
    sizes = split_session(_write(tmp_path / "a.jsonl", _entries()))
    assert sizes == {
        "user": 2,
        "assistant": 100,
        "result:codemode": 50,
        "note:mcp-hints": 30,
    }


def test_split_skips_bad_lines(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_text("not json\n" + json.dumps(_entries()[2]) + "\n", encoding="utf-8")
    assert split_session(path) == {"assistant": 100}


def test_summarise_sums_sessions_and_sorts_by_size(tmp_path: Path) -> None:
    a = _write(tmp_path / "a.jsonl", _entries())
    b = _write(tmp_path / "b.jsonl", _entries())
    report = summarise([a, b])
    lines = report.splitlines()
    assert "2 sessions" in lines[0]
    assert lines[4].startswith("| assistant | 200 ")
    assert "| note:mcp-hints | 60 |" in report
