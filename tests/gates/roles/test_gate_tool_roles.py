"""Tests that prompt text names tools by core tool role, not by frontend."""

from __future__ import annotations

from pathlib import Path

from fai_core import ToolRole
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

pytestmark = pytest.mark.real_prompts

_SHARED = (
    Path(__file__).resolve().parents[3] / "src" / "llm_prompts" / "prompts" / "shared"
)
_BASE_TOOLS = {
    ToolRole.READ: "view",
    ToolRole.SEARCH: "rg",
    ToolRole.FIND: "locate",
    ToolRole.SHELL: "sh",
    ToolRole.EDIT: "modify",
    ToolRole.WRITE: "create",
    ToolRole.SPAWN_AGENT: "spawn",
}


def _render(
    monkeypatch: pytest.MonkeyPatch, relative: str, extra: dict[ToolRole, str]
) -> str:
    frontend = new_frontend(monkeypatch, native_tools=_BASE_TOOLS | extra)
    source = (_SHARED / relative).read_text(encoding="utf-8")
    return render_text(source, frontend, features_stub())


def _withheld_line(text: str) -> str:
    return next(
        line for line in text.splitlines() if "You cannot write or edit files" in line
    )


def test_surveyor_names_the_notebook_tool_the_frontend_maps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(
        monkeypatch, "agents/surveyor.md", {ToolRole.NOTEBOOK_EDIT: "nb_edit"}
    )
    assert "`nb_edit`" in _withheld_line(text)


def test_surveyor_names_no_notebook_tool_where_the_frontend_has_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(monkeypatch, "agents/surveyor.md", {})
    assert "notebook" not in _withheld_line(text).lower()


def test_team_constraints_name_the_stop_tool_the_frontend_maps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(
        monkeypatch, "includes/team-constraints.md", {ToolRole.STOP_AGENT: "halt_agent"}
    )
    assert "call `halt_agent`" in text


def test_team_constraints_name_no_stop_tool_where_the_frontend_has_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(monkeypatch, "includes/team-constraints.md", {})
    assert "stop a teammate" in text
    assert "call `" not in text


def test_spawn_prompt_names_the_read_tools_the_frontend_maps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(monkeypatch, "skills/spawn-prompt/SKILL.md", {})
    rows = text.splitlines()
    start = next(i for i, row in enumerate(rows) if "shell-restricted" in row)
    line = " ".join(rows[start : start + 2])
    for name in ("view", "rg", "locate", "sh"):
        assert f"`{name}`" in line
