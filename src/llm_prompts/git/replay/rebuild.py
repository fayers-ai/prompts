"""Rebuild a local main onto its upstream with its local commits replayed."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import Path

from .resolution import drop_resolve_worktree, record_resolution
from ..main_sync import (
    LocalCommit,
    SyncResult,
    _Bail,
    _blocked,
    _earlier_main,
    _local_commits,
    _read,
    _replay,
    _save_refs,
    _Stopped,
    resolve_worktree,
    run_git,
)


def _replay_locals(
    repo: Path,
    local: Sequence[LocalCommit],
    merge_base: str,
    tip: str,
    drops: Collection[str],
    keep: Path | None,
) -> tuple[str, int]:
    """Replay the local commits after ``merge_base`` onto ``tip``, and return the new tip and the replayed count."""
    replayed = 0
    untouched = tip == merge_base
    for commit in local:
        if commit.sha in drops:
            untouched = False
            continue
        if untouched:
            tip = commit.sha
            continue
        new_tip = _replay(repo, tip, commit, keep, reuse=True)
        replayed += new_tip != tip
        tip = new_tip
    return tip, replayed


def _move_main(
    repo: Path, head: str, tip: str, result: SyncResult, replayed: int
) -> SyncResult:
    """Reset main to the rebuilt ``tip`` and return ``result``, or a failed result."""
    if tip == head:
        drop_resolve_worktree(repo, tip)
        return result
    saved = _save_refs(repo, _earlier_main(repo, head))
    if saved.returncode != 0:
        return SyncResult("failed", detail=saved.stderr.strip())
    reset = run_git(repo, "reset", "--keep", tip)
    if reset.returncode != 0:
        return SyncResult("failed", detail=reset.stderr.strip())
    drop_resolve_worktree(repo, tip)
    return result._replace(replayed=replayed)


def rebuild_local(repo: Path, base: str, drops: Collection[str]) -> SyncResult:
    """Move local main onto ``base`` with its local commits replayed, except the dropped ones.

    A replay that conflicts with no recorded resolution stops the rebuild and leaves its merge in ``resolve_worktree``. The next rebuild records the hand resolution staged there with git rerere, and stores its whole tree for that merge, which it replays onto main. The worktree stays until main holds its resolution, or while its conflicts are unresolved until the rebuild replays its merge no more, and a rebuild stops while it holds changes that are not staged.

    Args:
        repo: The local clone, on its main branch.
        base: The ref local commits are counted from.
        drops: Local commit shas to leave out.

    Returns:
        ``rebuilt`` with the count of replayed commits and ``notes`` on dropped resolve worktrees, ``stopped`` at a conflict waiting for its hand resolution, or a failed result. Neither of the last two changes main.
    """
    if blocked := _blocked(repo):
        return blocked
    try:
        branch = _read(repo, "symbolic-ref", "--short", "-q", "HEAD").strip()
        if branch != "main":
            raise _Bail(f"{repo} has {branch or 'no branch'} checked out, not main")
        merge_base = _read(repo, "merge-base", "HEAD", base).strip()
        local = _local_commits(repo, merge_base)
        recorded = record_resolution(repo, [commit.sha for commit in local])
        keep = None if recorded.held else resolve_worktree(repo)
        head, tip = _read(repo, "rev-parse", "HEAD", base).split()
        tip, replayed = _replay_locals(repo, local, merge_base, tip, drops, keep)
        result = SyncResult("rebuilt", notes=recorded.notes)
        return _move_main(repo, head, tip, result, replayed)
    except _Stopped as stopped:
        return SyncResult("stopped", detail=f"main left untouched: {stopped}")
    except _Bail as bail:
        return SyncResult("failed", detail=f"main left untouched: {bail}")
