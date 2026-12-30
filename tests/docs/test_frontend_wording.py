"""Docs say guard-fed behaviour holds on Pi and Claude Code."""

from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent.parent
BOTH = re.compile(r"Pi (and|or) Claude Code")
PI_ONLY = re.compile(r"\bPi only\b|\bonly on Pi\b|\bon Pi alone\b", re.IGNORECASE)


def _lines(path: str) -> list[str]:
    return (ROOT / path).read_text(encoding="utf-8").splitlines()


def _line_with(path: str, needle: str) -> str:
    hits = [line for line in _lines(path) if needle in line]
    assert len(hits) == 1, f"{path}: {len(hits)} lines hold {needle!r}"
    return hits[0]


def test_readme_features_say_guards_reach_pi_and_claude_code() -> None:
    write_once = _line_with("README.md", "- Write a behaviour once")
    hooks = _line_with("README.md", "- Hooks run on the assistant's events")

    assert "A guard hook reaches Pi and Claude Code" in write_once
    assert "hook, and it reaches every supported assistant" not in write_once
    assert "On Pi and Claude Code, guards" in hooks


def test_features_hooks_bullets_say_pi_and_claude_code() -> None:
    bullets = [
        _line_with("docs/features.md", "block risky or wrong tool calls"),
        _line_with("docs/features.md", "guards also block a push"),
    ]

    for bullet in bullets:
        assert BOTH.search(bullet), bullet
        assert not bullet.startswith("- On Pi, "), bullet


def test_pi_doc_guard_paragraph_says_pi_and_claude_code() -> None:
    paragraph = _line_with("docs/pi.md", "The guard hooks (`CommitGuard`")

    assert "block risky commands on Pi and Claude Code." in paragraph
    assert not PI_ONLY.search(paragraph)
