"""``move_branch`` keeps a worktree that holds the branch in step."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.github.branch_move import move_branch

if TYPE_CHECKING:
    from pathlib import Path


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *args],  # ruff: ignore[start-process-with-partial-path]
        capture_output=True,
        text=True,
        check=True,
    ).stdout


@pytest.mark.real_io
def test_a_worktree_holding_the_branch_is_reset_when_the_recorded_path_differs(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "one")
    work = tmp_path / "work"
    _git(repo, "worktree", "add", "-q", "-b", "feat", str(work))
    (repo / "a.txt").write_text("two\n")
    _git(repo, "commit", "-qam", "two")
    (work / "mine.txt").write_text("keep\n")

    done = move_branch(repo, "feat", str(tmp_path / "gone"), "main", "--keep")

    assert done.returncode == 0
    assert (work / "a.txt").read_text() == "two\n"
    assert _git(work, "status", "--porcelain").strip() == "?? mine.txt"
