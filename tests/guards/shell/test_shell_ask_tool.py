"""Tests for the tool name the shell rules' Docker volume message gives."""

from __future__ import annotations

from typing import TYPE_CHECKING

import bashlex  # type: ignore[import-untyped]
from cline_hooks.handlers.commands import check_rules, extract_commands
from fai_core import ToolRole
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text

from llm_prompts import frontends
from llm_prompts.guards import gate, shell_rules
from llm_prompts.guards.shell_rules import ShellRules
from llm_prompts.render.core.frontend import frontend_has_tool_role

if TYPE_CHECKING:
    from pathlib import Path


def volume_message(monkeypatch: pytest.MonkeyPatch, env_key: str, value: str) -> str:
    """Return the `docker volume rm` block message when ``env_key`` is set."""
    for key in ("CLINE_HOOKS_FRONTEND", *gate._AGENT_SHELL_ENV):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(env_key, value)
    monkeypatch.setattr(shell_rules, "guards_active", lambda: True)
    commands = extract_commands(bashlex.parse("docker volume rm data"))
    return str(check_rules(commands, ShellRules().command_rules()))


ASK_TOOLS = {
    name: render_text("{{ tool_name(ToolRole.ASK_QUESTION) }}", frontends.get(name))
    for name in frontends.names()
    if frontend_has_tool_role(frontends.get(name), ToolRole.ASK_QUESTION)
}
WITH_ASK_TOOL = list(ASK_TOOLS)
WITHOUT_ASK_TOOL = [name for name in frontends.names() if name not in ASK_TOOLS]
SESSIONS = [("CLINE_HOOKS_FRONTEND", name, name) for name in WITH_ASK_TOOL] + [
    (key, "1", name) for key, name in gate._AGENT_SHELL_ENV.items() if name in ASK_TOOLS
]


@pytest.mark.parametrize(("env_key", "value", "frontend"), SESSIONS)
def test_volume_message_names_the_frontends_own_ask_tool(
    monkeypatch: pytest.MonkeyPatch, env_key: str, value: str, frontend: str
) -> None:
    assert f"`{ASK_TOOLS[frontend]}`" in volume_message(monkeypatch, env_key, value)


@pytest.mark.parametrize("frontend", WITHOUT_ASK_TOOL)
def test_volume_message_names_no_tool_for_a_frontend_without_an_ask_tool(
    monkeypatch: pytest.MonkeyPatch, frontend: str
) -> None:
    message = volume_message(monkeypatch, "CLINE_HOOKS_FRONTEND", frontend)
    assert "tool" not in message
    assert not any(tool in message for tool in ASK_TOOLS.values())


def test_volume_message_names_the_ask_tool_a_runtime_feature_gives(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    natives = {
        role: tool
        for role, tool in Pi.native_tools.items()
        if role != ToolRole.ASK_QUESTION
    }
    copy = new_frontend(monkeypatch, native_tools=natives)
    entry = tmp_path / copy.name / "extensions" / "entry.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text(
        f"// Entry.\n// Tools: interview (role: {ToolRole.ASK_QUESTION.value})\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [tmp_path]
    )

    message = volume_message(monkeypatch, "CLINE_HOOKS_FRONTEND", copy.name)

    assert "`interview`" in message
