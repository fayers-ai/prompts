from __future__ import annotations

import io
import json
from unittest.mock import patch

from cline_hooks._main import _run_hook
from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.plugin import plugins_override
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.guards.delegation.bash_timeout import (
    DEFAULT_BASH_TIMEOUT_SECONDS,
    BashTimeoutPlugin,
)


@pytest.fixture
def isolated_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cline_hooks.core.protocol._active_protocol", None)


PI_CALL = {"hook_event_name": "tool_call", "tool_name": "bash", "agent_id": "x"}
CLAUDE_CALL = {"hook_event_name": "PreToolUse", "tool_name": "Bash"}
FRONTEND = {"tool_call": Pi.name, "PreToolUse": ClaudeCode.name}


def _run(
    capsys: pytest.CaptureFixture[str],
    call: dict[str, str],
    tool_input: dict[str, object],
) -> str:
    payload = {"session_id": "s1", "cwd": ".", **call, "tool_input": tool_input}
    with (
        plugins_override([BashTimeoutPlugin()]),
        patch.dict("os.environ", {FRONTEND_ENV_KEY: FRONTEND[call["hook_event_name"]]}),
        patch("sys.stdin", io.StringIO(json.dumps(payload))),
        pytest.raises(SystemExit),
    ):
        _run_hook()
    return capsys.readouterr().out


@pytest.mark.usefixtures("isolated_protocol")
def test_pi_bash_call_without_a_timeout_gets_the_default_beside_its_command(
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = json.loads(_run(capsys, PI_CALL, {"command": "ls"}))
    assert output["updated_input"] == {
        "command": "ls",
        "timeout": DEFAULT_BASH_TIMEOUT_SECONDS,
    }


@pytest.mark.usefixtures("isolated_protocol")
def test_pi_bash_call_keeps_its_own_timeout(capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(capsys, PI_CALL, {"command": "ls", "timeout": 5}) == ""


@pytest.mark.usefixtures("isolated_protocol")
def test_other_frontends_are_unchanged(capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(capsys, CLAUDE_CALL, {"command": "ls"}) == ""
