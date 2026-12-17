"""Tests for the ``any:`` form of ``load_when``."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from llm_prompts.install import (
    _declared_condition,
    _frontmatter_values,
    _parse_roles,
    _passes_gate,
)

if TYPE_CHECKING:
    from pathlib import Path


def _rule(tmp_path: Path, gate: str) -> Path:
    path = tmp_path / "rule.md"
    path.write_text(f"---\nload_when: {gate}\n---\n\nbody\n", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("env", "command", "expected"),
    [
        ({"ANY_FLAG": "1"}, None, True),
        ({}, "/usr/bin/anytool", True),
        ({}, None, False),
    ],
)
def test_any_holds_when_one_member_holds(
    tmp_path: Path, env: dict[str, str], command: str | None, expected: bool
) -> None:
    rule = _rule(tmp_path, "any:env:ANY_FLAG|tool:anytool")
    with (
        patch.dict("os.environ", env, clear=True),
        patch("pathlib.Path.home", return_value=tmp_path),
        patch("llm_prompts.install.shutil.which", return_value=command),
    ):
        assert _passes_gate(rule) is expected


def test_any_in_a_list_still_needs_the_other_conditions(tmp_path: Path) -> None:
    rule = _rule(tmp_path, "[any:env:ANY_FLAG|tool:anytool, tool:other]")
    with (
        patch.dict("os.environ", {"ANY_FLAG": "1"}, clear=True),
        patch("llm_prompts.install.shutil.which", return_value=None),
    ):
        assert _passes_gate(rule) is False


def test_any_with_a_session_member_is_left_to_the_session() -> None:
    content = "---\nload_when: any:cwd:~/x|env:ANY_FLAG\n---\n"
    assert _parse_roles(content, "r.md") == frozenset({"when:any:cwd:~/x|env:ANY_FLAG"})


@pytest.mark.parametrize("gate", ["any:", "any:env:|tool:x", "any:|tool:x"])
def test_any_with_an_empty_member_is_rejected(gate: str) -> None:
    declared = _frontmatter_values(f"---\nload_when: {gate}\n---\n")
    with pytest.raises(ValueError, match="invalid load_when"):
        _declared_condition(declared, "r.md")
