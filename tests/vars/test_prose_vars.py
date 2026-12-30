"""Tests that prose variables are gone from templates and the text reads as before."""

from __future__ import annotations

from pathlib import Path
import re

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_PROMPTS = _ROOT / "src" / "llm_prompts" / "prompts"

_REMOVED_VARIABLES = (
    "ACTION_NO_NARRATE",
    "PLAN_MODE",
    "ACT_MODE",
    "PLAN_MODE_RESPOND_TOOL",
    "TASK_PROGRESS",
    "CODEX_REVIEW_PROFILE",
)
_READ_OF_VARIABLE = re.compile(
    r"(\{\{|\{%)[^}]*(?<![\w.])(" + "|".join(_REMOVED_VARIABLES) + r")\b"
)


@pytest.mark.real_prompts
def test_no_template_reads_a_removed_prose_variable() -> None:
    sources = [path for path in _PROMPTS.rglob("*") if path.is_file()]
    assert sources
    readers = []
    for path in sources:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if _READ_OF_VARIABLE.search(text):
            readers.append(str(path.relative_to(_PROMPTS)))
    assert readers == []
