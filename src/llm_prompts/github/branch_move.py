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


def worktree_holding(repo: Path, branch: str) -> str | None:
    """Return the path of the worktree that has ``branch`` checked out.

    Returns:
        The worktree path, or None when no worktree holds the branch.
    """
    listed = main_sync.run_git(repo, "worktree", "list", "--porcelain")
    if listed.returncode != 0:
        return None
    path = ""
    for line in listed.stdout.splitlines():
        if line.startswith("worktree "):
            path = line.removeprefix("worktree ")
        elif line == f"branch refs/heads/{branch}":
            return path
    return None


def move_branch(
    repo: Path, branch: str, path: str, target: str, *extra: str
) -> subprocess.CompletedProcess[str]:
    """Move ``branch`` to ``target``.

    Resets the worktree that holds it, found from git, else moves the ref.

    Returns:
        The finished git command.
    """
    held = worktree_holding(repo, branch)
    if held is None and has_worktree(repo, path):
        held = path
    if held is not None:
        command = ["git", "-C", held, "reset", *extra, target]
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
