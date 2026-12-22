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


def _sentence_with(path: str, needle: str) -> str:
    line = _line_with(path, needle)
    sentences = re.split(r"(?<=[.:])\s+", line)
    hits = [sentence for sentence in sentences if needle in sentence]
    assert hits, f"{path}: no sentence holds {needle!r}"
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
        _line_with("docs/features.md", "code quality checks flag"),
    ]

    for bullet in bullets:
        assert BOTH.search(bullet), bullet
        assert not bullet.startswith("- On Pi, "), bullet


def test_reference_guard_sections_say_pi_and_claude_code() -> None:
    contribute = _line_with("docs/reference.md", "refuses a PR without one")
    others = [
        _line_with("docs/reference.md", "each session works on at most this many"),
        _line_with("docs/reference.md", "that names an MCP server (`mcp__name__`)"),
        _line_with("docs/reference.md", "a main session that has run `compact_turns`"),
    ]

    assert "In a Pi or Claude Code session" in contribute
    assert "In a pi session" not in contribute
    for line in others:
        assert BOTH.search(line), line
        assert not line.startswith(("In pi,", "In Pi,")), line


def test_reference_settings_that_only_apply_on_pi_name_pi() -> None:
    needles = [
        "`require_tier`",
        "`cache_compact_tokens`",
        "`compact_tokens` context tokens",
    ]

    for needle in needles:
        sentence = _sentence_with("docs/reference.md", needle)
        assert re.search(r"\bpi\b", sentence, re.IGNORECASE), sentence


def test_pi_doc_guard_paragraph_says_pi_and_claude_code() -> None:
    paragraph = _line_with("docs/pi.md", "The guard hooks (`CommitGuard`")

    assert "block risky commands on Pi and Claude Code." in paragraph
    receipts = "`fai-prompts contribute` checks the same receipts in a "
    assert receipts + "Pi or Claude Code session" in paragraph
    assert not PI_ONLY.search(paragraph)
