"""The guards stay on where the config file is broken."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.hooks.agent_call import hook_call, use_fresh_home

if TYPE_CHECKING:
    from pathlib import Path
    import subprocess

pytestmark = pytest.mark.real_io

SHELL_CALLS = {
    Pi.name: {"hook_event_name": "tool_call", "tool_name": "bash"},
    ClaudeCode.name: {"hook_event_name": "PreToolUse", "tool_name": "Bash"},
}


@pytest.fixture(params=["not TOML", "not UTF-8", "unreadable"])
def broken_config(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Return a config file in a fresh home that the hook cannot use."""
    use_fresh_home(tmp_path, monkeypatch)
    path = tmp_path / "config" / "llm-prompts" / "config.toml"
    path.parent.mkdir(parents=True)
    if request.param == "unreadable":
        path.mkdir()
    else:
        path.write_bytes(b"[work\n" if request.param == "not TOML" else b"\xff\xfe")
    return path


def _hook(
    frontend: str, cwd: Path, **fields: object
) -> subprocess.CompletedProcess[str]:
    payload = {"session_id": "s", "cwd": str(cwd), **fields}
    return hook_call(payload, {**os.environ, "CLINE_HOOKS_FRONTEND": frontend})


@pytest.mark.usefixtures("broken_config")
@pytest.mark.parametrize("frontend", SHELL_CALLS)
def test_only_a_damaging_command_is_blocked(frontend: str, tmp_path: Path) -> None:
    damaging, normal = (
        _hook(
            frontend,
            tmp_path,
            **SHELL_CALLS[frontend],
            tool_input={"command": command},
        )
        for command in (f"rm -rf {tmp_path / 'data'}", "ls")
    )
    assert (damaging.returncode, normal.returncode) == (2, 0), (damaging, normal)
    assert "rm -rf" in damaging.stderr


@pytest.mark.parametrize(
    ("frontend", "event", "user_key"),
    [
        (Pi.name, "session_start", "system_message"),
        (ClaudeCode.name, "SessionStart", "systemMessage"),
    ],
)
def test_a_session_start_tells_the_user_which_file_is_broken(
    frontend: str, event: str, user_key: str, broken_config: Path, tmp_path: Path
) -> None:
    run = _hook(frontend, tmp_path, hook_event_name=event, source="startup")

    assert run.returncode == 0, run
    note = json.loads(run.stdout)[user_key]
    assert note.count(str(broken_config)) == 1
