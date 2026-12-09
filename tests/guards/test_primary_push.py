"""Tests for pushes from a primary checkout."""

from __future__ import annotations

import logging
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards.primary_checkout import PrimaryCheckoutGuard

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io

PUSH = "git push origin HEAD:main"
GIT = shutil.which("git") or "git"


def _git(directory: Path, *args: str) -> None:
    subprocess.run(
        [GIT, "-C", str(directory), "-c", "user.name=t", "-c", "user.email=t", *args],
        check=True,
        capture_output=True,
    )


def _blocks(directory: Path, command: str) -> bool:
    result = PrimaryCheckoutGuard().on_hook(
        "PreShell",
        logger=logging.getLogger(__name__),
        workspace_roots=[str(directory)],
        command=command,
        agent_id="fork",
    )
    return result is not None


@pytest.fixture
def primary(tmp_path: Path) -> Path:
    """Return a primary checkout on main with two commits fast-forwarded in."""
    path = tmp_path / "primary"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    _git(tmp_path, "init", "-q", "-b", "main", str(path))
    (path / "a.txt").write_text("a")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-q", "-m", "base")
    _git(path, "remote", "add", "origin", str(tmp_path / "origin.git"))
    _git(path, "push", "-q", "-u", "origin", "main")
    _fast_forward(path, tmp_path / "w")
    return path


def _fast_forward(path: Path, worktree: Path) -> None:
    _git(path, "worktree", "add", "-q", "--detach", str(worktree))
    _git(worktree, "commit", "-q", "--allow-empty", "-m", "one")
    _git(worktree, "commit", "-q", "--allow-empty", "-m", "two")
    _git(path, "merge", "-q", "--ff-only", _head(worktree))


def _head(directory: Path) -> str:
    return subprocess.run(
        [GIT, "-C", str(directory), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.mark.parametrize(
    "command",
    [
        PUSH,
        "git push",
        "git push origin main",
        "git push -u origin HEAD:refs/heads/main",
        (
            "git fetch origin && git -P log --oneline HEAD..origin/main"
            f" && git grep -n '^<<<<<<<' HEAD; {PUSH}"
        ),
    ],
)
def test_allows_pushing_commits_fast_forwarded_in_from_a_worktree(
    primary: Path, command: str
) -> None:
    assert not _blocks(primary, command)


@pytest.mark.parametrize(
    "command",
    [
        "git push --force origin HEAD:main",
        "git push origin +HEAD:main",
        "git push origin HEAD:other",
        "git push origin HEAD:main HEAD:other",
        "git push origin w:main",
        "git push origin --delete main",
        "git push origin :main",
        "git commit -q --allow-empty -m x; git push",
    ],
)
def test_blocks_other_pushes_of_fast_forwarded_commits(
    primary: Path, command: str
) -> None:
    assert _blocks(primary, command)


def test_blocks_a_push_from_a_tree_that_is_not_clean(primary: Path) -> None:
    (primary / "a.txt").write_text("changed")
    assert _blocks(primary, PUSH)
    _git(primary, "add", "a.txt")
    assert _blocks(primary, PUSH)
    _git(primary, "commit", "-q", "-m", "here")
    _git(primary, "reset", "-q", "--hard", "HEAD~1")
    (primary / "new.txt").write_text("new")
    assert _blocks(primary, PUSH)


def test_blocks_a_mix_of_fast_forwarded_and_local_commits(
    primary: Path, tmp_path: Path
) -> None:
    _git(primary, "commit", "-q", "--allow-empty", "-m", "here")
    assert _blocks(primary, PUSH)
    _fast_forward(primary, tmp_path / "w2")
    assert _blocks(primary, PUSH)


def test_blocks_a_push_with_no_outgoing_commits(primary: Path) -> None:
    _git(primary, "push", "-q", "origin", "main")
    assert _blocks(primary, PUSH)


def test_blocks_a_push_from_a_branch_that_is_not_the_primary_branch(
    tmp_path: Path,
) -> None:
    path = tmp_path / "primary"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    _git(tmp_path, "init", "-q", "-b", "dev", str(path))
    _git(path, "commit", "-q", "--allow-empty", "-m", "base")
    _git(path, "remote", "add", "origin", str(tmp_path / "origin.git"))
    _git(path, "push", "-q", "origin", "dev:main", "dev")
    _git(path, "branch", "-q", "--set-upstream-to=origin/dev")
    _fast_forward(path, tmp_path / "w")
    assert _blocks(path, "git push origin HEAD:dev")
    assert _blocks(path, "git push")


def test_allows_a_commit_in_a_repo_with_no_remote(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    assert not _blocks(tmp_path, "git commit -m x")
