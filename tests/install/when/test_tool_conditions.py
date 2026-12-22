"""Tests for where ask-user, agent-teams, cross-session and ask-codex install."""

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

if TYPE_CHECKING:
    from fai_core import Frontend

pytestmark = pytest.mark.usefixtures("bare_tree")

_SHARED = Path(__file__).parents[3] / "src/llm_prompts/prompts/shared"
_AGENT_TEAMS_ENV = "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"
_ASK_USER_HEADING = "# Asking the user"


def _install(tmp_path: Path, frontend: type[Frontend], *, codex: bool = False) -> Path:
    """Install the real gated rules and the ask-codex skill into a fake home."""
    home = tmp_path / "home"
    home.mkdir()
    overlay = tmp_path / "overlay"
    rules = overlay / "shared" / "rules"
    rules.mkdir(parents=True)
    for name in ("ask-user.md", "agent-teams.md", "cross-session.md"):
        shutil.copy(_SHARED / "rules" / name, rules / name)
    shutil.copytree(
        _SHARED / "skills" / "ask-codex", overlay / "shared" / "skills" / "ask-codex"
    )

    def which(command: str, path: str | None = None) -> str | None:
        return f"/usr/bin/{command}" if codex and command == Codex.name else None

    with (
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install.shutil.which", side_effect=which),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[overlay]),
    ):
        install_main([frontend.name])
    return home


def _rules_text(home: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in home.rglob("*.md"))


def test_claude_code_with_agent_teams_installs_the_team_and_session_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_AGENT_TEAMS_ENV, "1")

    text = _rules_text(_install(tmp_path, ClaudeCode))

    assert _ASK_USER_HEADING in text
    assert "# Agent teams: coordinate through the team" in text
    assert "# Cross-session messaging" in text


@pytest.mark.parametrize(
    ("frontend", "on_path", "installed"),
    [
        (ClaudeCode, True, True),
        (ClaudeCode, False, False),
        (Codex, True, False),
        (Pi, True, True),
        (Pi, False, True),
    ],
)
def test_ask_codex_installs_for_cross_author_delegates_or_codex_on_path(
    tmp_path: Path, frontend: type[Frontend], on_path: bool, installed: bool
) -> None:
    home = _install(tmp_path, frontend, codex=on_path)

    assert any(home.rglob("ask-codex/SKILL.md")) is installed


def test_ask_codex_installs_for_a_new_frontend_like_pi_without_codex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frontend = new_frontend(monkeypatch, like=Pi)
    add_spawn_tool(tmp_path / "overlay", frontend)

    home = _install(tmp_path, frontend)

    assert any(home.rglob("ask-codex/SKILL.md"))


@pytest.mark.parametrize(
    ("frontend", "installed"),
    [(Codex, True), (Opencode, True), (Kiro, False), (Antigravity, False)],
)
def test_ask_user_installs_where_the_frontend_can_ask_a_question(
    tmp_path: Path, frontend: type[Frontend], installed: bool
) -> None:
    home = _install(tmp_path, frontend)

    assert (_ASK_USER_HEADING in _rules_text(home)) is installed
