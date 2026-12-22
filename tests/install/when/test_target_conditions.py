"""Tests for where delegation, planning, spawn-prompt and two lead rules install."""

from __future__ import annotations

from pathlib import Path
import shutil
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

from llm_prompts.install import main as install_main
from llm_prompts.size.guard import measured_skill_gate

if TYPE_CHECKING:
    from fai_core import Frontend

_SHARED = Path(__file__).parents[3] / "src/llm_prompts/prompts/shared"
_UNGATED = {
    "# Check feasibility before designing",
    "# Scope discipline during execution",
}
_DELEGATING = {"# Delegation", "# Planning", "# Spawn prompt contract"}


def _installed_headings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, frontend: type[Frontend]
) -> set[str]:
    """Install the real rules and skill into a fake home and return their headings."""
    home = tmp_path / "home"
    home.mkdir()
    overlay = tmp_path / "overlay"
    rules = overlay / "shared" / "rules"
    rules.mkdir(parents=True)
    for name in (
        "delegation.md",
        "planning.md",
        "feasibility.md",
        "scope-discipline.md",
    ):
        shutil.copy(_SHARED / "rules" / name, rules / name)
    shutil.copytree(
        _SHARED / "skills" / "spawn-prompt",
        overlay / "shared" / "skills" / "spawn-prompt",
    )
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


def test_size_guard_skips_ask_codex_for_codex() -> None:
    gate = measured_skill_gate(Codex.name)

    with patch(
        "llm_prompts.install.shutil.which", return_value=f"/usr/bin/{Codex.name}"
    ):
        assert not gate(_SHARED / "skills" / "ask-codex")
