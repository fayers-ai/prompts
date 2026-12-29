"""Tests that templates name tools by core tool role and read no TOOL_ variable."""

from __future__ import annotations

from pathlib import Path
import re

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_PROMPTS = _ROOT / "src" / "llm_prompts" / "prompts"

_READ_OF_TOOL_VARIABLE = re.compile(r"(\{\{|\{%)[^}]*(?<![\w.])TOOL_[A-Z_]+\b")


@pytest.mark.real_prompts
def test_no_template_reads_a_tool_variable() -> None:
    sources = [path for path in _PROMPTS.rglob("*") if path.is_file()]
    assert sources
    texts = {
        path: path.read_text(encoding="utf-8", errors="ignore") for path in sources
    }
    assert [
        str(path.relative_to(_PROMPTS))
        for path, text in texts.items()
        if _READ_OF_TOOL_VARIABLE.search(text)
    ] == []
