from __future__ import annotations

import io
import json
from typing import TYPE_CHECKING
from unittest.mock import patch

from cline_hooks._main import _run_hook
from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.plugin import load_plugins, plugins_override
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.guards.delegation.fork_watch import ForkWatchPlugin

if TYPE_CHECKING:
    from cline_hooks.core.plugin import HooksPlugin

FORK_CALL = {"hook_event_name": "tool_call", "tool_name": "bash", "agent_id": "x"}
WATCH = "fai-prompts watch cmd 'sleep 1' --until ok"


def _run(
    capsys: pytest.CaptureFixture[str],
    call: dict[str, str],
    command: str,
    *,
    plugins: list[HooksPlugin] | None = None,
) -> tuple[str, str]:
    payload = {
        "session_id": "s1",
        "cwd": "/work",
        **call,
        "tool_input": {"command": command, "timeout": 5},
    }
    with (
        plugins_override(plugins or [ForkWatchPlugin()]),
        patch.dict("os.environ", {FRONTEND_ENV_KEY: Pi.name}),
        patch("sys.stdin", io.StringIO(json.dumps(payload))),
        pytest.raises(SystemExit),
    ):
        _run_hook()
    captured = capsys.readouterr()
    return captured.out, captured.err


def test_the_main_agents_watch_is_unchanged(capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(capsys, {**FORK_CALL, "agent_id": ""}, WATCH) == ("", "")


@pytest.mark.parametrize(
    "command", ["ls", "echo fai-prompts watch", "fai-prompts install"]
)
def test_other_fork_commands_are_unchanged(
    capsys: pytest.CaptureFixture[str], command: str
) -> None:
    assert _run(capsys, FORK_CALL, command) == ("", "")


def test_a_chained_command_the_guards_block_is_still_blocked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    out, err = _run(
        capsys, FORK_CALL, "rm -f x; fai-prompts watch cmd", plugins=load_plugins()
    )
    assert "updated_input" not in out
    assert "rm -f is not allowed" in err


@pytest.mark.parametrize(
    "command",
    [
        f"{WATCH} --timeout 600",
        f"{WATCH} --timeout=0",
        f"{WATCH} --t 5.5",
        f"{WATCH} --help",
        "/usr/bin/fai-prompts watch -h",
        "fai-prompts watch --help",
        "fai-prompts watch gh-pr --help | head -20",
        "fai-prompts watch gh-pr --help | tail",
        "fai-prompts watch gh-pr owner/repo#1 --until ci=pass --timeout 540",
    ],
)
def test_a_forks_bounded_or_help_watch_is_unchanged(
    capsys: pytest.CaptureFixture[str], command: str
) -> None:
    assert _run(capsys, FORK_CALL, command) == ("", "")


@pytest.mark.parametrize(
    "command",
    [
        WATCH,
        f"{WATCH} --timeout 601",
        f"{WATCH} --timeout nan",
        f"{WATCH} --timeout inf",
        f"{WATCH} -- tool --timeout 5",
        f"{WATCH} --timeout 5 $X",
        f"{WATCH} --timeout 5; {WATCH}",
        f"{WATCH} --timeout 5 && {WATCH}",
        f"for i in 1 2; do echo; {WATCH} --timeout 5; done",
        f"{WATCH} --timeout 5 \\\n--timeout 900",
        "fai-prompts watch --",
        f"{WATCH} x\r--help",
        f"{WATCH} | head",
        "fai-prompts watch --help | sh",
        "fai-prompts watch --help | head | sh",
        "fai-prompts watch --help | head; rm x",
        "fai-prompts watch --help | head && rm x",
        f"{WATCH} --timeout 5 | cat",
        f"{WATCH} --timeout 5 >out",
        f"{WATCH} #--timeout 5",
        f"{WATCH} --timeout 5 a#b --timeout 900",
        f"{WATCH} --timeout 5 &",
        f"{WATCH} --timeout 5 2>&1",
        "cd /work && fai-prompts watch gh-pr owner/repo#1 --timeout 540; cd -",
        f"echo ok\n{WATCH}",
        f"/usr/bin/{WATCH}",
    ],
)
def test_a_forks_unbounded_or_compound_watch_is_blocked_with_how_to_wait(
    capsys: pytest.CaptureFixture[str], command: str
) -> None:
    out, err = _run(capsys, FORK_CALL, command)
    assert "updated_input" not in out
    assert "--timeout 600" in err
    assert "own bash call" in err
    assert "lead" in err
