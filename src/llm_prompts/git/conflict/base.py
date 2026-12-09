"""Find where a branch tip conflicts with its base branch."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.git.main_sync import run_git

if TYPE_CHECKING:
    from pathlib import Path


def base_conflict(repo: Path, base: str, tip: str) -> str:
    """Return the paths where ``tip`` conflicts with ``base``, and how to fix it.

    Returns:
        The conflict and the fix, or "" when ``tip`` merges into ``base`` cleanly.
    """
    merged = run_git(repo, "merge-tree", "--write-tree", "--name-only", base, tip)
    if merged.returncode != 1:
        return ""
    paths = ", ".join(merged.stdout.split("\n\n")[0].splitlines()[1:])
    return (
        f"conflicts with {base} in {paths}: rebase by hand with"
        f" `git rebase {base}`, then re-run contribute"
    )
