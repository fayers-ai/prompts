"""Run the hook binary on a pi pre-tool event, as the pi bridge sends it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

_RECORD = """\
import sys
from pathlib import Path
from llm_prompts.guards.receipts import add_review, review_key
add_review(Path(sys.argv[1]), review_key(Path(sys.argv[1])))
"""


def use_fresh_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the hook's home, config, data and state directories under `tmp_path`."""
    for name, folder in [
        ("HOME", "home"),
        ("PI_CODING_AGENT_DIR", "agent"),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
    ]:
        monkeypatch.setenv(name, str(tmp_path / folder))


def pi_call(
    tool_name: str,
    tool_input: dict[str, object],
    cwd: Path,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the hook binary on a pi `tool_call` event, as the pi bridge does.

    Returns:
        The finished hook process.
    """
    payload = {
        "hook_event_name": "tool_call",
        "tool_name": tool_name,
        "tool_input": tool_input,
        "cwd": str(cwd),
        "session_id": "s",
    }
    return subprocess.run(
        [sys.executable, "-m", "cline_hooks"],
        input=json.dumps(payload) + "\n",
        env={**os.environ, "CLINE_HOOKS_FRONTEND": "pi", **(env or {})},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def shell_call(
    command: str, cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the hook binary on a pi `tool_call` event for a bash command.

    Returns:
        The finished hook process.
    """
    return pi_call("bash", {"command": command}, cwd, env)


def record_review(repo: Path) -> None:
    """Store both pr-review receipts for the repo's diff, in a process as the hook."""
    subprocess.run([sys.executable, "-c", _RECORD, str(repo)], check=True)


def assert_blocked(run: subprocess.CompletedProcess[str], reason: str) -> None:
    """Fail unless the run blocked: exit 2, the reason on stderr, no note on stdout."""
    if (run.returncode, run.stdout) != (2, "") or reason not in run.stderr:
        pytest.fail(f"expected a block naming {reason!r}, got {run!r}")
