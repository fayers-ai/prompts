"""Sync targets."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from llm_prompts.common.cli.display_name import display_name

from ...git import worktrees
from ...git.worktrees import (
    RECORD_HINT as _RECORD_HINT,
    WorktreeEntry,
)
from .body import _sections, contribute_branch
from .commands import _pr_list, _refs_moved
from .entries import _cached_refs
from .models import Target
from .record import (
    SyncOptions,
    _dependencies_first,
    _find,
    _repo_key,
    checkouts,
    edit_record,
)
from .repo_sync import _RepoSync


def copy_recorded(
    repo: Path, entries: list[WorktreeEntry], others: Sequence[WorktreeEntry], tool: str
) -> tuple[int, list[WorktreeEntry], bool]:
    """Copy one repo's ready worktrees into its local main and return the status, the updated entries and whether a recorded branch is gone.

    Every line it prints starts with ``[tool]``. A conflict waiting for its hand resolution leaves main as it is and the status 0.
    """
    sync = _RepoSync(
        repo,
        entries,
        True,
        "",
        others,
        tool,
        label=f"[{display_name(tool)}] ",
        ready_only=True,
    )
    status, updated = sync.copy_only()
    return status, updated, sync.branch_gone


def rescan_record(repo: Path, entries: list[WorktreeEntry], login: str) -> list[str]:
    """Record each open PR of mine whose branch is checked out in a worktree; return what was added."""
    key = _repo_key(repo)
    open_by_branch = {
        item["headRefName"]: item
        for item in _pr_list(repo, "open", "number,headRefName,headRefOid,body")
    }
    lines: list[str] = []
    for checkout in checkouts(repo):
        item = open_by_branch.get(
            contribute_branch(login, checkout.branch)
        ) or open_by_branch.get(checkout.branch)
        if item is None:
            continue
        found = WorktreeEntry(
            key,
            checkout.branch,
            str(checkout.path),
            item["number"],
            "OPEN",
            item["headRefOid"],
            why=_sections(item["body"] or "").get("Why", ""),
        )
        old = next(
            (e for e in entries if (e.repo, e.branch) == (key, checkout.branch)), None
        )
        if old is None:
            entries.append(found)
        else:
            entries[entries.index(old)] = old._replace(
                path=found.path,
                pr=found.pr,
                pr_state=found.pr_state,
                remote_head=old.remote_head or found.remote_head,
            )
        lines.append(f"{checkout.branch}: recorded with PR #{item['number']}")
    return lines


def _only_target(
    targets: Sequence[Target], entries: list[WorktreeEntry], only: str
) -> list[Target]:
    """Return the targets that record ``only``, or none after printing why there is not exactly one."""
    found = [t for t in targets if _find(entries, _repo_key(t[1]), only)]
    if len(found) != 1:
        print(
            f"{only}: recorded in several tools; name the tool with --tool"
            if found
            else f"{only}: not recorded{_RECORD_HINT}"
        )
        return []
    return found


def _edit_one(
    tool: str,
    repo: Path,
    entries: list[WorktreeEntry],
    options: SyncOptions,
    tools: Sequence[Target],
) -> int:
    try:
        print(edit_record(tool, repo, entries, options, tools))
    except LookupError as error:
        print(error)
        return 1
    return 0


def _load_entries(path: Path, options: SyncOptions) -> list[WorktreeEntry] | None:
    """Return the recorded entries, none for a corrupt record unless rescanning, which starts over."""
    try:
        return worktrees.load_entries(path)
    except worktrees.CorruptRecord as error:
        print(error)
        return [] if options.rescan else None


def _sync_locked(
    targets: Sequence[Target],
    login: str,
    options: SyncOptions,
    tools: Sequence[Target],
    deferred: list[_RepoSync] | None = None,
) -> int:
    """Edit the record or sync each target, leaving each repo's publish to the caller through ``deferred`` when given."""
    path = worktrees.record_path()
    if (entries := _load_entries(path, options)) is None:
        return 1
    editing = options.edits_record
    status = 0
    if options.only and not (targets := _only_target(targets, entries, options.only)):
        return 1
    if not (editing or options.rescan):
        targets = _dependencies_first(targets, entries)
    for tool, repo, _ in targets:
        key = _repo_key(repo)
        if options.rescan:
            for line in rescan_record(repo, entries, login):
                print(line)
            continue
        if editing:
            status = max(status, _edit_one(tool, repo, entries, options, tools))
            continue
        entries = _cached_refs(entries)
        mine = [e for e in entries if e.repo == key]
        others = [e for e in entries if e.repo != key]
        sync = _RepoSync(
            repo, mine, options.apply, login, others, tool, selected=options.only
        )
        if deferred is None:
            repo_status, updated = sync.run()
        else:
            repo_status, updated = sync.prepare()
            deferred.append(sync)
        status = max(status, repo_status)
        entries = [e for e in entries if e.repo != key] + updated
    if editing or options.rescan or options.apply:
        worktrees.save_entries(path, entries)
    return status


def sync_targets(
    targets: Sequence[Target],
    login: str,
    options: SyncOptions,
    tools: Sequence[Target] = (),
) -> int:
    """Edit the record or sync each target's recorded worktrees; return the highest status.

    ``tools`` are the tools a link may name, ``targets`` when empty.
    """
    _refs_moved()
    if options.only and options.apply and not options.edits_record:
        from ..sync.branch import sync_branch

        return sync_branch(targets, login, options, tools or targets)
    try:
        with worktrees.locked(worktrees.record_path()):
            return _sync_locked(targets, login, options, tools or targets)
    except worktrees.LockHeld as error:
        print(error)
        return 1
