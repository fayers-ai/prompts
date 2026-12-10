"""Move a recorded branch to a new tip, with or without a worktree holding it."""

from __future__ import annotations

from pathlib import Path
import subprocess

from llm_prompts.git import main_sync, worktrees


def has_worktree(repo: Path, path: str) -> bool:
    """Return whether ``path`` is still a linked worktree of ``repo``.

    Returns:
        True when the directory exists and belongs to ``repo``.
    """
    return bool(path) and Path(path).is_dir() and worktrees.belongs_to(repo, Path(path))


def move_branch(
    repo: Path, branch: str, path: str, target: str, *extra: str
) -> subprocess.CompletedProcess[str]:
    """Move ``branch`` to ``target``.

    Resets its worktree when one holds it, else moves the ref.

    Returns:
        The finished git command.
    """
    if has_worktree(repo, path):
        command = ["git", "-C", path, "reset", *extra, target]
    else:
        command = ["git", "-C", str(repo), "update-ref", f"refs/heads/{branch}", target]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def open_branch_kept(repo: Path, branch: str, state: str | None) -> bool:
    """Return whether a PR in ``state`` is open and ``branch`` still exists.

    Returns:
        True when the entry stays recorded without a worktree.
    """
    ref = f"refs/heads/{branch}"
    return (
        state == "OPEN"
        and main_sync.run_git(repo, "rev-parse", "--verify", "--quiet", ref).returncode
        == 0
    )
