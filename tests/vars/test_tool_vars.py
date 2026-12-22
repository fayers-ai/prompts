"""Tests that templates name tools by core tool role and read no TOOL_ variable."""

from __future__ import annotations

from pathlib import Path
import re
from typing import TYPE_CHECKING

from fai_core import ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.kiro import Kiro
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[2]
_PROMPTS = _ROOT / "src" / "llm_prompts" / "prompts"

_READ_OF_TOOL_VARIABLE = re.compile(r"(\{\{|\{%)[^}]*(?<![\w.])TOOL_[A-Z_]+\b")

_DELEGATION = "shared/rules/delegation.md"
_PLANNING = "shared/rules/planning.md"
_REASONER = "shared/agents/reasoner.md"
_REFINE_PLAN = "shared/skills/refine-plan/SKILL.md"
_EAGLE_VISION = "shared/skills/eagle-vision/SKILL.md"
_CRITERIA = "shared/skills/eagle-vision/plan/criteria.md"
_SCOPED_FILES = (
    _REASONER,
    "claude-code/agents/coordinator.md",
    _PLANNING,
    "shared/rules/002-skill-usage.md",
    _DELEGATION,
    _EAGLE_VISION,
    _CRITERIA,
    _REFINE_PLAN,
)


def _render(relative: str, frontend: type[Frontend]) -> str:
    return render_text((_PROMPTS / relative).read_text(encoding="utf-8"), frontend)


def _without_role(
    monkeypatch: pytest.MonkeyPatch, like: type[Frontend], role: ToolRole
) -> type[Frontend]:
    tools = {r: name for r, name in like.native_tools.items() if r != role}
    return new_frontend(monkeypatch, like=like, native_tools=tools)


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


@pytest.mark.real_prompts
@pytest.mark.parametrize("path", [_DELEGATION, _PLANNING, _REASONER])
def test_spawn_tool_shows_the_native_name(path: str) -> None:
    assert f"`{Codex.native_tools[ToolRole.SPAWN_AGENT]}`" in _render(path, Codex)


@pytest.mark.real_prompts
@pytest.mark.parametrize("path", [_DELEGATION, _PLANNING, _REASONER, _REFINE_PLAN])
def test_text_names_no_spawn_tool_where_the_frontend_has_none(
    monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    copy = _without_role(monkeypatch, Codex, ToolRole.SPAWN_AGENT)
    rendered = _render(path, copy)
    for name in ("Agent", "fork", Codex.native_tools[ToolRole.SPAWN_AGENT]):
        assert f"`{name}`" not in rendered


@pytest.mark.real_prompts
def test_workflow_tool_runs_the_script_with_its_parameter() -> None:
    rendered = _render(_EAGLE_VISION, ClaudeCode)
    workflow = ClaudeCode.native_tools[ToolRole.WORKFLOW]
    lines = [line for line in rendered.splitlines() if f"`{workflow}`" in line]
    assert lines
    assert any("`script`" in line for line in lines)


@pytest.mark.real_prompts
@pytest.mark.parametrize("path", [_EAGLE_VISION, _CRITERIA, _DELEGATION])
def test_text_names_no_workflow_tool_where_the_frontend_has_none(path: str) -> None:
    workflow = ClaudeCode.native_tools[ToolRole.WORKFLOW]
    assert f"`{workflow}`" not in _render(path, Codex)


@pytest.mark.real_prompts
def test_by_hand_build_maps_tool_names_to_the_frontends_own() -> None:
    rendered = _render(_EAGLE_VISION, Codex)
    assert re.search(r"map[^\n]*tool name", rendered)


@pytest.mark.real_prompts
def test_ask_tool_shows_the_native_name_or_is_left_out() -> None:
    paths = (_EAGLE_VISION, _CRITERIA, _REFINE_PLAN)
    asked = "\n".join(_render(path, Codex) for path in paths)
    assert f"`{Codex.native_tools[ToolRole.ASK_QUESTION]}`" in asked
    unasked = "\n".join(_render(path, Kiro) for path in paths)
    assert ClaudeCode.native_tools[ToolRole.ASK_QUESTION] not in unasked


@pytest.mark.real_prompts
@pytest.mark.parametrize("path", _SCOPED_FILES)
def test_renamed_claude_code_copy_renders_like_claude_code(
    monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    source = (_PROMPTS / path).read_text(encoding="utf-8")
    renamed = render_text(source, copy, features_stub())
    renamed = renamed.replace(copy.display_name, ClaudeCode.display_name)
    expected = render_text(source, ClaudeCode, features_stub())
    assert renamed.replace(copy.name, ClaudeCode.name) == expected
