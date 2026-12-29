"""Each guard blocks its call through the pi hook, not only adds a note after it."""

from __future__ import annotations

from pathlib import Path

import pytest
from support.git_repo import git, linked_worktree, staged_repo
from support.hooks.agent_call import assert_blocked, pi_call

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("pi_session")]


@pytest.fixture
def pi_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the hook a fresh home."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")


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
    assert_blocked(pi_call("bash", {"command": command}, tmp_path), reason)


def test_shell_rules_block_a_stash_in_a_linked_worktree(
    worktree: Path,
) -> None:
    assert_blocked(pi_call("bash", {"command": "git stash"}, worktree), "stash")


def test_commit_guard_blocks_a_push_mid_rebase(worktree: Path) -> None:
    Path(git(worktree, "rev-parse", "--absolute-git-dir"), "rebase-merge").mkdir()
    assert_blocked(pi_call("bash", {"command": "git push"}, worktree), "in progress")
