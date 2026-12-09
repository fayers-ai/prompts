"""Find where a branch tip conflicts with its base branch."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.git.main_sync import run_git

if TYPE_CHECKING:
    from pathlib import Path


def conflicted_paths(repo: Path, ours: str, theirs: str) -> str:
    """Return the comma-separated paths where ``ours`` and ``theirs`` conflict."""
    merged = run_git(repo, "merge-tree", "--write-tree", "--name-only", ours, theirs)
    if merged.returncode != 1:
        return ""
    return ", ".join(merged.stdout.split("\n\n")[0].splitlines()[1:])


def base_conflict(repo: Path, base: str, tip: str) -> str:
    """Return the paths where ``tip`` conflicts with ``base``, and how to fix it.

    Returns:
        The conflict and the fix, or "" when ``tip`` merges into ``base`` cleanly.
    """
    paths = conflicted_paths(repo, base, tip)
    return paths and (
        f"conflicts with {base} in {paths}: rebase by hand with"
        f" `git rebase {base}`, then re-run contribute"
    )
