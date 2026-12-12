"""Reasons to skip a branch."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ...git.worktrees import WorktreeEntry
from .commands import _branch_exists, _commit_identity, _commit_shas, _contains


def _on_main_only(repo: Path, base: str, entry: WorktreeEntry, sha: str) -> bool:
    """Return whether ``sha`` is on local main but not on ``base`` and is not the entry's own copy."""
    return (
        _contains(repo, sha, "main")
        and not _contains(repo, sha, base)
        and _commit_identity(repo, sha) != entry.copied
    )


def _held_branch(
    repo: Path,
    base: str,
    entry: WorktreeEntry,
    commits: Sequence[str],
    entries: Sequence[WorktreeEntry],
) -> str | None:
    """Return a branch whose first commit, in any version, is among ``commits``.

    A branch sharing its first commit with another holds it only when it has more commits.
    """
    identities = [_commit_identity(repo, sha) for sha in commits]
    for other in entries:
        if other.branch == entry.branch or not _branch_exists(repo, other.branch):
            continue
        theirs = _commit_shas(repo, base, f"refs/heads/{other.branch}")
        first = _commit_identity(repo, theirs[0]) if theirs else None
        if first in identities and (
            first != identities[0] or len(theirs) < len(commits)
        ):
            return other.branch
    return None


def _skip_reason(
    repo: Path,
    base: str,
    entry: WorktreeEntry,
    ref: str,
    entries: Sequence[WorktreeEntry],
) -> str | None:
    """Return why ``ref`` is not copied or pushed, or None when it has commits of its own on its floor."""
    commits = _commit_shas(repo, base, ref)
    if not commits:
        return "no commits"
    local_main = [sha for sha in commits if _on_main_only(repo, base, entry, sha)]
    if held := _held_branch(repo, base, entry, commits, entries):
        return f"holds commits of {held}"
    return "holds local main commits" if local_main else None
