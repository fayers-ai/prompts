"""Each prompt-source edit gate blocks a pi file call, not only adds a note after it."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import llm_prompts
from llm_prompts.size.limits import FINALS, MAX_LINE_CHARS, RULE_LINES

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("pi_session")]

RULES = Path(llm_prompts.__file__).parent / "prompts" / "shared" / "rules"
PROBE = RULES / "999-edit-gate-probe.md"
SIZE_BLOCK = "Blocked: this edit would breach the prompt-size guard."
SENTENCE = "The agent reads the file before it edits the file."
LONG_LINE = " ".join([SENTENCE] * (MAX_LINE_CHARS // len(SENTENCE) + 1))


@pytest.fixture
def pi_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the hook a fresh home."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")


def pi_call(
    tool_name: str, path: Path, **tool_input: object
) -> subprocess.CompletedProcess[str]:
    """Run the hook binary on a pi file tool call, as the pi bridge does."""
    payload = {
        "hook_event_name": "tool_call",
        "tool_name": tool_name,
        "tool_input": {"path": str(path), **tool_input},
        "cwd": str(path.parent),
        "session_id": "s",
    }
    return subprocess.run(
        [sys.executable, "-m", "cline_hooks"],
        input=json.dumps(payload) + "\n",
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def assert_blocked(run: subprocess.CompletedProcess[str], *reasons: str) -> None:
    """Assert a pi block: exit 2, each reason on stderr and no note on stdout."""
    assert (run.returncode, run.stdout) == (2, ""), run
    for reason in reasons:
        assert reason in run.stderr, run.stderr


@pytest.mark.parametrize(
    ("body", "metric"),
    [
        pytest.param(
            f"{SENTENCE}\n" * (FINALS[RULE_LINES] + 1), RULE_LINES, id="size-budget"
        ),
        pytest.param(f"{LONG_LINE}\n", "no_long_lines", id="long-line"),
        pytest.param(
            f"- {SENTENCE}\n{SENTENCE}\n",
            "no_lazy_continuations",
            id="lazy-continuation",
        ),
        pytest.param(
            "The agent finds the seam in the code.\n", "prompt_lint", id="prompt-lint"
        ),
    ],
)
def test_size_guard_blocks_a_prompt_source_write(body: str, metric: str) -> None:
    run = pi_call("write", PROBE, content=f"# Probe\n\n{body}")

    assert_blocked(run, SIZE_BLOCK, metric)


def test_skill_owner_gate_blocks_a_write_to_another_sources_skill(
    tmp_path: Path,
) -> None:
    skill = tmp_path / "otherpkg/prompts/shared/skills/git-usage/SKILL.md"

    run = pi_call("write", skill, content="# git-usage\n")

    assert_blocked(run, "Blocked: the skill git-usage belongs to the prompt source")


def test_size_guard_blocks_a_prompt_source_edit() -> None:
    heading = "# Rule Sources\n"
    edit = {"oldText": heading, "newText": f"{heading}\n{LONG_LINE}\n"}

    run = pi_call("edit", RULES / "000-rule-sources.md", edits=[edit])

    assert_blocked(run, SIZE_BLOCK, "no_long_lines")
