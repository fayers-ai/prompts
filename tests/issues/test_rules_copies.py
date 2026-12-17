"""Every copy of the ranking rules matches `score.py`."""

from __future__ import annotations

from pathlib import Path

import pytest

from llm_prompts.issues import score

ROOT = Path(__file__).resolve().parents[2]
COPIES = [
    ROOT / "src/llm_prompts/prompts/shared/skills/file-issue/SKILL.md",
    ROOT / "docs/reference.md",
]


@pytest.mark.parametrize("path", COPIES, ids=lambda p: p.name)
def test_copy_matches_score_py(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    start = text.index(score.START)
    end = text.index(score.END) + len(score.END)
    assert text[start:end] == score.block()
