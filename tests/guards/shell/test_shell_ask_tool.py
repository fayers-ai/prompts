"""Tests for the tool name the shell rules' Docker volume message gives."""

from __future__ import annotations

import bashlex  # type: ignore[import-untyped]
from cline_hooks.handlers.commands import check_rules, extract_commands
from fai_core import ToolRole
import pytest

from llm_prompts import frontends
from llm_prompts.guards import gate, shell_rules
from llm_prompts.guards.shell_rules import ShellRules


def volume_message(monkeypatch: pytest.MonkeyPatch, env_key: str, value: str) -> str:
    """Return the `docker volume rm` block message when ``env_key`` is set."""
    for key in ("CLINE_HOOKS_FRONTEND", *gate._AGENT_SHELL_ENV):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(env_key, value)
    monkeypatch.setattr(shell_rules, "guards_active", lambda: True)
    commands = extract_commands(bashlex.parse("docker volume rm data"))
    return str(check_rules(commands, ShellRules().command_rules()))


ASK_TOOLS = {
    name: frontends.get(name).tool_name(ToolRole.ASK_QUESTION)
    for name in frontends.names()
}
WITH_ASK_TOOL = [name for name, tool in ASK_TOOLS.items() if tool]
WITHOUT_ASK_TOOL = [name for name, tool in ASK_TOOLS.items() if not tool]
SESSIONS = [("CLINE_HOOKS_FRONTEND", name, name) for name in WITH_ASK_TOOL] + [
    (key, "1", name) for key, name in gate._AGENT_SHELL_ENV.items()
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
    assert not any(tool in message for tool in ASK_TOOLS.values() if tool)
