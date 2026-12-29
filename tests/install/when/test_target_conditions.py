"""Tests for where delegation, planning, spawn-prompt and two lead rules install."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core.definitions.ai.frontends.antigravity import Antigravity
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.opencode import Opencode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import add_spawn_tool, new_frontend
from support.install.core_tree import write_tree

from llm_prompts.install import main as install_main
from llm_prompts.size.guard import measured_skill_gate

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

_UNGATED = {
    "# Check feasibility before designing",
    "# Scope discipline during execution",
}
_DELEGATING = {"# Delegation", "# Planning", "# Spawn prompt contract"}
_SOURCES = {
    "rules/delegation.md": (
        "---\n"
        "roles: lead\n"
        "audience: team\n"
        "load_when: tool-role:spawn-agent\n"
        "---\n"
        "\n"
        "# Delegation\n"
    ),
    "rules/planning.md": (
        "---\n"
        "audience: writer\n"
        "roles: lead\n"
        "load_when: tool-role:spawn-agent\n"
        "---\n"
        "\n"
        "# Planning\n"
    ),
    "rules/feasibility.md": (
        "---\nroles: lead\n---\n\n# Check feasibility before designing\n"
    ),
    "rules/scope-discipline.md": (
        "---\nroles: lead\n---\n\n# Scope discipline during execution\n"
    ),
    "skills/spawn-prompt/SKILL.md": (
        "---\n"
        "name: spawn-prompt\n"
        "description: The spawn-prompt skill.\n"
        "load_when: tool-role:spawn-agent\n"
        "---\n"
        "\n"
        "# Spawn prompt contract\n"
    ),
}
_ASK_CODEX = (
    "---\n"
    "name: ask-codex\n"
    "description: The ask-codex skill.\n"
    "load_when: [any:has:cross-author-delegates|tool:codex, "
    "any:has:cross-author-delegates|author-differs:codex]\n"
    "---\n"
    "\n"
    "# Ask codex\n"
)


def _installed_headings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, frontend: type[Frontend]
) -> set[str]:
    """Install synthetic rules and a skill into a fake home, return their headings."""
    home = tmp_path / "home"
    home.mkdir()
    overlay = tmp_path / "overlay"
    write_tree(overlay / "shared", _SOURCES)
    manifest = tmp_path / "installed.json"
    monkeypatch.setattr("llm_prompts.install.Path.home", lambda: home)
    monkeypatch.setattr("llm_prompts.install.shutil.which", lambda *_a, **_k: None)
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_k: [overlay]
    )
    monkeypatch.setattr("llm_prompts.render.manifest.manifest_path", lambda: manifest)
    install_main([frontend.name])
    lines = {
        line
        for path in home.rglob("*.md")
        for line in path.read_text(encoding="utf-8").splitlines()
    }
    return lines & (_UNGATED | _DELEGATING)


@pytest.mark.usefixtures("bare_tree")
@pytest.mark.parametrize(
    ("frontend", "expected"),
    [
        (ClaudeCode, _UNGATED | _DELEGATING),
        (Pi, _UNGATED | _DELEGATING),
        (Opencode, _UNGATED | _DELEGATING),
        (Codex, _UNGATED | _DELEGATING),
        (Antigravity, _UNGATED | _DELEGATING),
        (Kiro, _UNGATED),
    ],
)
def test_delegation_prompts_install_only_where_an_agent_can_be_spawned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frontend: type[Frontend],
    expected: set[str],
) -> None:
    assert _installed_headings(tmp_path, monkeypatch, frontend) == expected


@pytest.mark.usefixtures("bare_tree")
def test_a_new_frontend_like_pi_installs_the_delegation_prompts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frontend = new_frontend(monkeypatch, like=Pi)
    add_spawn_tool(tmp_path / "overlay", frontend)

    headings = _installed_headings(tmp_path, monkeypatch, frontend)

    assert headings == _UNGATED | _DELEGATING


def test_size_guard_skips_ask_codex_for_codex(tmp_path: Path) -> None:
    write_tree(tmp_path, {"ask-codex/SKILL.md": _ASK_CODEX})
    gate = measured_skill_gate(Codex.name)

    with patch(
        "llm_prompts.install.shutil.which", return_value=f"/usr/bin/{Codex.name}"
    ):
        assert not gate(tmp_path / "ask-codex")
