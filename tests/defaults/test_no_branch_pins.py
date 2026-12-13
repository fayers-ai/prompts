"""Tests that no git source is pinned to a branch."""

from __future__ import annotations

from pathlib import Path

from llm_prompts.github.contribute.skip import _branch_pins

_PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"


def test_branch_pins_names_each_git_source_pinned_to_a_branch() -> None:
    text = (
        "[tool.uv.sources]\n"
        'a = { git = "https://example.com/a.git", branch = "feat/x" }\n'
        'b = { git = "https://example.com/b.git", rev = "abc" }\n'
        'c = { git = "https://example.com/c.git" }\n'
        'd = { path = "../d" }\n'
    )

    assert _branch_pins(text) == {"a": "feat/x"}


def test_pyproject_pins_no_git_source_to_a_branch() -> None:
    pins = _branch_pins(_PYPROJECT.read_text(encoding="utf-8"))

    assert pins == {}, f"Pin these to a tag or rev, or leave them unpinned: {pins}"
