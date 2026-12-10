"""Record, keep and drop the hand resolution a rebuild of local main leaves in its resolve worktree."""

from __future__ import annotations

import shlex
from typing import TYPE_CHECKING, NamedTuple

from llm_prompts.git.main_sync import (
    _EARLIER_MAINS_IDENTITY,
    _RERERE,
    _RESOLVE_STEPS,
    _Bail,
    _merge_tree,
    _read,
    _resolution_file,
    _Stopped,
    resolve_worktree,
    run_git,
)

if TYPE_CHECKING:
    from collections.abc import Collection
    from pathlib import Path

_IGNORED_NAMES = 3


class Recorded(NamedTuple):
    """What recording the resolve worktree found."""

    held: bool = False
    notes: tuple[str, ...] = ()


def record_resolution(repo: Path, replays: Collection[str]) -> Recorded:
    """Record the hand resolution left in the resolve worktree with git rerere, and store its staged tree under the ref its merge names.

    A worktree with unresolved conflicts whose merge replays none of ``replays``, the commits this rebuild replays, is removed instead.

    Returns:
        ``held`` while the worktree's conflicts are unresolved and its merge is still replayed, and a note for a removed worktree.

    Raises:
        _Stopped: The worktree has changes that are not staged, ignored files, or names no merge, or unresolved conflicts it names no merge for.
    """
    work = resolve_worktree(repo)
    if not work.exists():
        return Recorded()
    drop = f"git worktree remove --force {shlex.quote(str(work))}"
    named = _resolution_file(work)
    if run_git(work, "ls-files", "--unmerged").stdout:
        if not named.exists():
            raise _Stopped(
                f"conflicts in {work} are unresolved; {_RESOLVE_STEPS}, or drop them"
                f" with: {drop}"
            )
        trees = _read(repo, "rev-parse", *(f"{rev}^{{tree}}" for rev in replays))
        if named.read_text(encoding="utf-8").split("/")[-2] in trees.split():
            return Recorded(held=True)
        _read(repo, "worktree", "remove", "--force", str(work))
        return Recorded(
            notes=(f"dropped {work}: the copy it holds is no longer replayed",)
        )
    unstaged = [
        line
        for line in _read(
            work, "status", "--porcelain", "--ignored", "--untracked-files=all"
        ).splitlines()
        if line[1] != " "
    ]
    if any(not line.startswith("!!") for line in unstaged):
        raise _Stopped(f"{work} has changes that are not staged; {_RESOLVE_STEPS}")
    if unstaged:
        raise _Stopped(
            f"ignored files block {work}:"
            f" {', '.join(line[3:] for line in unstaged[:_IGNORED_NAMES])}"
            f"{', ...' if len(unstaged) > _IGNORED_NAMES else ''}"
            "; move or delete them, then rerun"
        )
    if not named.exists():
        raise _Stopped(
            f"{work} names no merge to reuse its resolution for; save its changes,"
            f" then drop it with: {drop}"
        )
    _read(work, *_RERERE, "rerere")
    commit = _read(
        repo,
        "commit-tree",
        _read(work, "write-tree").strip(),
        "-m",
        "llm-prompts: hand resolution",
        env=_EARLIER_MAINS_IDENTITY,
    ).strip()
    _read(repo, "update-ref", named.read_text(encoding="utf-8"), commit)
    return Recorded()


def drop_resolve_worktree(repo: Path, tip: str) -> None:
    """Remove the resolve worktree once main commit ``tip`` holds the resolution stored for it."""
    work = resolve_worktree(repo)
    if not work.exists():
        return
    try:
        ref = _resolution_file(work).read_text(encoding="utf-8")
        held = _merge_tree(repo, ref.rpartition("/")[2], tip, ref)
        if held != _read(repo, "rev-parse", f"{tip}^{{tree}}").strip():
            return
    except _Bail:
        return
    run_git(repo, "worktree", "remove", "--force", str(work))
