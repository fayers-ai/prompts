"""Each guard blocks a Claude Code call through the hook, not only adds a note."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from support.git_repo import git, linked_worktree, staged_repo
from support.hooks.agent_call import hook_call

if TYPE_CHECKING:
    import subprocess

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("claude_session")]


@pytest.fixture
def claude_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the hook a fresh home."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "claude-code")


def claude_call(
    tool_name: str,
    tool_input: dict[str, object],
    cwd: Path,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the hook on a Claude Code `PreToolUse` event."""
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool_name,
        "tool_input": tool_input,
        "cwd": str(cwd),
        "session_id": "s",
        "transcript_path": str(cwd / "transcript.jsonl"),
    }
    return hook_call(payload, {**os.environ, **(env or {})})


def assert_blocked(run: subprocess.CompletedProcess[str], *reasons: str) -> None:
    """Assert a Claude Code block: exit 2 with each reason on stderr."""
    assert run.returncode == 2, run
    for reason in reasons:
        assert reason in run.stderr, run.stderr


def bash(command: str, cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the hook on a Claude Code Bash call."""
    return claude_call("Bash", {"command": command}, cwd, env)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Return a primary checkout with one commit and a staged change."""
    return staged_repo(tmp_path)


@pytest.fixture
def worktree(repo: Path, tmp_path: Path) -> Path:
    """Return a linked worktree of the repo on its own branch."""
    return linked_worktree(repo, tmp_path)


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        ("docker compose down -v", "volume"),
    ],
)
def test_shell_rules_block(command: str, reason: str, tmp_path: Path) -> None:
    assert_blocked(bash(command, tmp_path), reason)


def test_shell_rules_block_a_stash_in_a_linked_worktree(worktree: Path) -> None:
    assert_blocked(bash("git stash", worktree), "stash")


def test_commit_guard_blocks_a_push_mid_rebase(worktree: Path) -> None:
    Path(git(worktree, "rev-parse", "--absolute-git-dir"), "rebase-merge").mkdir()
    assert_blocked(bash("git push", worktree), "in progress")
