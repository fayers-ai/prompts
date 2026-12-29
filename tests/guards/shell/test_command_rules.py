from __future__ import annotations

from contextlib import suppress
import io
import json
from typing import TYPE_CHECKING
from unittest.mock import patch

from cline_hooks._main import _run_hook
from cline_hooks.core.plugin import plugins_override
from cline_hooks.frontends.pi.protocol import PiProtocol
import pytest

from llm_prompts.guards.shell.nodes import blocked_prefix
from llm_prompts.guards.shell.rules.command_rules import CommandRulesPlugin

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def _frontend_name() -> str:
    spec = PiProtocol.frontend_spec
    assert spec is not None
    return spec.name


@pytest.fixture
def run(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Callable[..., str]:
    """Run a shell line through the pre-shell hook handler and return its stderr."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", _frontend_name())

    def call(command: str, **fields: str) -> str:
        payload = {
            "session_id": "s1",
            "cwd": str(tmp_path),
            "hook_event_name": "tool_call",
            "tool_name": "bash",
            "agent_id": "x",
            "tool_input": {"command": command, "timeout": 5},
            **fields,
        }
        with (
            plugins_override([CommandRulesPlugin()]),
            patch("sys.stdin", io.StringIO(json.dumps(payload))),
            suppress(SystemExit),
        ):
            _run_hook()
        return capsys.readouterr().err

    return call


@pytest.mark.parametrize(
    ("command", "step"),
    [
        ("echo hi && rm -f x", "rm -f x"),
        ("rm -rf x", "rm -rf x"),
        ("rm --force x", "rm --force x"),
        ("a=(1 2); rm -f x", "rm -f x"),
        ("for ((i=0;i<3;i++)); do echo; done; rm -f x", "rm -f x"),
        ("[[ -f x ]] && rm -f x", "rm -f x"),
    ],
)
def test_the_real_pre_shell_handler_keeps_the_step_line(
    run: Callable[..., str], command: str, step: str
) -> None:
    assert f"Blocked step: `{step}`. Nothing ran." in run(command)


@pytest.mark.parametrize("command", ["rm x", "rm -r x", "echo rm -f x", "true"])
def test_other_commands_are_allowed(run: Callable[..., str], command: str) -> None:
    assert run(command) == ""


def test_a_nested_call_is_blocked_too(run: Callable[..., str]) -> None:
    assert "rm -f is not allowed" in run("rm -f x", parent_tool_call_id="parent1")


def test_blocked_step_shows_newlines() -> None:
    assert "a \\n b" in blocked_prefix("git commit -m 'a\nb'", 1)
