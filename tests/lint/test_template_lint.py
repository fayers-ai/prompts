"""Tests for the Jinja AST lint run by ``dev check``."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from llm_prompts.render.lint import run_lint

if TYPE_CHECKING:
    from pathlib import Path


def _root(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_unknown_enum_member_fails(tmp_path: Path) -> None:
    root = _root(tmp_path, {"a.md": "{{ Capability.NOPE }} {{ Capability['NOPE2'] }}"})
    errors = run_lint(root, {})
    assert any("Capability.NOPE" in e for e in errors)
    assert any("Capability.NOPE2" in e for e in errors)


def test_unknown_variable_fails_in_inactive_branch(tmp_path: Path) -> None:
    root = _root(tmp_path, {"a.md": "{% if false %}{{ MISSING }}{% endif %}"})
    assert run_lint(root, {}) == ["a.md: unknown variable MISSING"]


def test_variables_are_scoped_to_the_include_chain(tmp_path: Path) -> None:
    root = _root(
        tmp_path,
        {
            "top.md": "{% set X = 1 %}{% include 'part.md' %}",
            "part.md": "{{ X }}",
            "other.md": "{{ X }}",
        },
    )
    assert run_lint(root, {}) == ["other.md: unknown variable X"]


def test_variables_are_scoped_to_the_target_agent(tmp_path: Path) -> None:
    for agent, names in {"one": ["ONLY_ONE"], "two": ["ONLY_TWO"]}.items():
        (tmp_path / agent).mkdir()
        (tmp_path / agent / "vars.json").write_text(
            json.dumps(dict.fromkeys(names, "x")), encoding="utf-8"
        )
        (tmp_path / agent / "a.md").write_text("{{ ONLY_ONE }}", encoding="utf-8")
    assert run_lint(tmp_path, {}) == ["two/a.md: unknown variable ONLY_ONE"]


def test_agent_comparison_over_allowlist_fails(tmp_path: Path) -> None:
    source = "{% set AGENT = 'x' %}{% if AGENT == 'pi' %}x{% endif %}"
    root = _root(tmp_path, {"a.md": source})
    assert run_lint(root, {}) == ["a.md: 1 AGENT comparison(s), allowed 0"]


def test_agent_comparison_below_allowlist_fails(tmp_path: Path) -> None:
    root = _root(tmp_path, {"a.md": "plain"})
    errors = run_lint(root, {"a.md": 1})
    assert len(errors) == 1
    assert "Lower the allowlist" in errors[0]


def test_shipped_prompts_pass() -> None:
    assert run_lint() == []
