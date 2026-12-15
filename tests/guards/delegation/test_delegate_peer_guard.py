from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from cline_hooks.core.vocabulary import CanonicalTool, PluginScope
import pytest

from llm_prompts.guards.delegation.delegate_peer_guard import DelegatePeerGuardPlugin

if TYPE_CHECKING:
    from cline_hooks.core.plugin import HookResult

MAIN: dict[str, object] = {}
DELEGATE: dict[str, object] = {"agent_id": "x"}

SEND_COMMANDS = [
    "herdr agent prompt 1-2 'hello'",
    "cd app && herdr agent prompt 1-2 hi",
    "hc send peer hello",
]


def _run(command: str, agent: dict[str, object]) -> HookResult | None:
    kwargs = {"tool_name": CanonicalTool.SHELL, "command": command, **agent}
    return DelegatePeerGuardPlugin().on_hook(
        PluginScope.PRE_SHELL, logger=logging.getLogger(), **kwargs
    )


@pytest.mark.parametrize("command", SEND_COMMANDS)
def test_a_delegate_is_blocked_from_messaging_a_peer_session(command: str) -> None:
    result = _run(command, DELEGATE)
    assert result is not None
    assert result.block is not None
    assert "report" in result.block


@pytest.mark.parametrize("command", SEND_COMMANDS)
def test_the_main_thread_may_message_a_peer_session(command: str) -> None:
    assert _run(command, MAIN) is None


@pytest.mark.parametrize("command", ["herdr agent list", "ls", "echo hc send"])
def test_a_delegate_may_run_other_commands(command: str) -> None:
    assert _run(command, DELEGATE) is None
