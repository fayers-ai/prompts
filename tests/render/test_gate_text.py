"""Tests that prompt text gates on core frontend capabilities, not frontend names."""

from __future__ import annotations

import json
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_NAME_CHECK_ALLOWLIST = _ROOT / ".github" / "name-check-allowlist.json"
_AGENT_ALLOWLIST = (
    _ROOT / "src" / "llm_prompts" / "render" / "lint" / "agent_allowlist.json"
)
_PROMPTS_PREFIX = "src/llm_prompts/prompts/"


def test_agent_allowlist_is_empty() -> None:
    assert json.loads(_AGENT_ALLOWLIST.read_text(encoding="utf-8")) == {}


def test_name_check_allowlist_has_no_prompt_text_entry() -> None:
    entries = json.loads(_NAME_CHECK_ALLOWLIST.read_text(encoding="utf-8"))
    assert [
        key
        for key in entries
        if key.startswith(_PROMPTS_PREFIX) and not key.endswith(".py")
    ] == []
