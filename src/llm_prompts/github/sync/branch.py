"""Sync one recorded branch without holding the shared locks while it publishes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.git import worktrees
from llm_prompts.github.contribute import SyncOptions, Target, _RepoSync, _sync_locked
from llm_prompts.tools.auto_update import busy_message, lock, lock_wait

if TYPE_CHECKING:
    from collections.abc import Sequence


def sync_branch(
    targets: Sequence[Target],
    login: str,
    options: SyncOptions,
    tools: Sequence[Target],
) -> int:
    """Sync the ``--only`` branch, holding the update and record locks only while it edits local main and the record, not while it publishes."""
    path = worktrees.record_path()
    deferred: list[_RepoSync] = []
    try:
        with lock(wait=lock_wait()) as held:
            if not held:
                print(busy_message())
                return 1
            with worktrees.locked(path, lock_wait()):
                status = _sync_locked(targets, login, options, tools, deferred)
        for sync in deferred:
            sync.publish()
            status = max(status, sync.status)
            published = {
                (e.repo, e.branch): e for e in filter(sync.chosen, sync.entries)
            }
            with worktrees.locked(path, lock_wait()):
                worktrees.save_entries(
                    path,
                    [
                        published.get((e.repo, e.branch), e)
                        for e in worktrees.load_entries(path)
                    ],
                )
    except (worktrees.LockHeld, worktrees.CorruptRecord) as error:
        print(error)
        return 1
    return status
