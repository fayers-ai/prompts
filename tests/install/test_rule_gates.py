"""Tests for the per-target ``load_when`` override on rules."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from llm_prompts.install import _Agent, _collect_content_srcs

if TYPE_CHECKING:
    from pathlib import Path


def test_target_load_when_overrides_rule_gate(tmp_path: Path) -> None:
    (tmp_path / "gated.md").write_text(
        "---\nload_when: tool:sometool\ncodex_load_when: []\n---\n", encoding="utf-8"
    )
    with patch("llm_prompts.install.shutil.which", return_value=None):
        collected = {
            name: _collect_content_srcs(
                _Agent(name=name, root_dir=tmp_path, dirs={}), "rules", tmp_path, [], []
            )
            for name in ("codex", "claude-code")
        }
    assert [len(c) for c in collected.values()] == [1, 0]
