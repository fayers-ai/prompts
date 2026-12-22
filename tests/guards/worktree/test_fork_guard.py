from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING
from unittest.mock import patch

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.vocabulary import CanonicalTool, PluginScope
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.guards.worktree.fork_guard import ForkGuardPlugin

if TYPE_CHECKING:
    from cline_hooks.core.plugin import HookResult

LEAD: dict[str, object] = {}
FORK: dict[str, object] = {"agent_id": "x"}


def _run_command(command: str, agent: dict[str, object]) -> HookResult | None:
    kwargs = {"tool_name": CanonicalTool.SHELL, "command": command, **agent}
    with patch.dict(os.environ, {FRONTEND_ENV_KEY: Pi.name}):
        return ForkGuardPlugin().on_hook(
            PluginScope.PRE_SHELL, logger=logging.getLogger(), **kwargs
        )


@pytest.mark.parametrize(
    "command",
    [
        "pytest tests/test_a.py",
        "PYTEST_XDIST_AUTO_NUM_WORKERS=4 just test",
        "uv run pytest -x",
        "python -m pytest",
        "cd app && cargo test --lib",
        "pnpm test",
        "npm run test",
        "pnpm run test -- --watch",
        "uv run --locked pytest",
        "just",
        "cd app && just",
    ],
)
def test_the_lead_is_pointed_to_a_fork_for_a_test_run(command: str) -> None:
    result = _run_command(command, LEAD)
    assert result is not None
    assert result.block is None
    assert any("fork" in note for note in result.notes)


@pytest.mark.parametrize("command", ["pytest tests", "just test"])
def test_a_fork_runs_tests_itself(command: str) -> None:
    assert _run_command(command, FORK) is None


@pytest.mark.parametrize(
    "command",
    [
        "ls",
        "git status",
        "echo pytest",
        "just build",
        "just --list",
        "npm run build",
        "grep test src",
        "uv sync",
    ],
)
def test_the_lead_runs_other_commands(command: str) -> None:
    assert _run_command(command, LEAD) is None


@pytest.mark.parametrize(
    "command",
    ["gdb ./app", "python -m pdb script.py", "uv run ipdb x.py", "dlv debug ."],
)
def test_the_lead_is_pointed_to_a_fork_for_debugging(command: str) -> None:
    result = _run_command(command, LEAD)
    assert result is not None
    assert result.block is None
    assert "debugging" in result.notes[0]
    assert _run_command(command, FORK) is None
