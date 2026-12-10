"""The README and docs/ follow the wording checks the prompt sources do."""

from __future__ import annotations

from pathlib import Path

import pytest

from llm_prompts.size.guard import _scan_lines

ROOT = Path(__file__).resolve().parent.parent.parent
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]


@pytest.mark.parametrize("path", DOCS, ids=lambda path: path.name)
def test_prose_passes_the_prompt_lint(path: Path) -> None:
    lint = _scan_lines(path.read_text(encoding="utf-8")).lint

    assert {number: sorted(names) for number, names in lint.items()} == {}
