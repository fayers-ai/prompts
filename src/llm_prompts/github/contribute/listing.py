"""List targets with their diff size."""

from __future__ import annotations

from collections.abc import Collection, Sequence
import json
from pathlib import Path
import subprocess
from typing import NamedTuple

from llm_prompts.common.cli.display_name import display_name

from ...git import worktrees
from ...git.worktrees import WorktreeEntry
from .body import PrBodyCheckError, _missing_on_base
from .commands import (
    _branch_exists,
    _commit_shas,
    _git,
    _git_cached,
    _refs_moved,
    _track,
)
from .landed import base_ref, open_prs
from .models import _PR_LIMITS_PATH, Commit, Target
from .record import _repo_key
from .skip import _skip_reason


class YappyLimits(NamedTuple):
    """The slightly-yappy line limit and the lockfiles it leaves out."""

    lines: int
    lockfiles: frozenset[str]


def yappy_limits(repo: Path, base: str) -> YappyLimits:
    """Read the slightly-yappy limits from the PR body limits committed on ``base``."""
    try:
        limits = json.loads(_git_cached(repo, "show", f"{base}:{_PR_LIMITS_PATH}"))
    except subprocess.CalledProcessError as error:
        raise _missing_on_base(_PR_LIMITS_PATH) from error
    return YappyLimits(limits["yappyTiers"][0]["lines"], frozenset(limits["lockfiles"]))


def _count_numstat(numstat: str, lockfiles: Collection[str]) -> tuple[int, bool]:
    """Return the lines a numstat changes outside ``lockfiles``, and whether it has a binary file."""
    total, binary = 0, False
    for row in numstat.splitlines():
        added, deleted, path = row.split("\t", 2)
        if added == "-":
            binary = True
        elif path.rsplit("/", 1)[-1] not in lockfiles:
            total += int(added) + int(deleted)
    return total, binary


def _diff_lines(repo: Path, floor: str, ref: str) -> tuple[int, bool]:
    """Count the lines ``ref`` changes on ``floor`` outside lockfiles, and say whether it has a binary file."""
    return _count_numstat(
        _git("diff", "--numstat", "--no-renames", f"{floor}...{ref}", repo=repo),
        yappy_limits(repo, floor).lockfiles,
    )


def _overlap_block(
    repo: Path, number: int | None, branch: str, commits: Sequence[Commit]
) -> str | None:
    """Return why ``commits`` include a commit of another open PR, else None."""
    shas = {c.sha for c in commits}
    subjects = {c.subject for c in commits}
    return next(
        (
            f"it carries a commit of PR #{o.pr.number} ({o.branch}), "
            "wait for that PR to merge, then rebase onto the base"
            for o in open_prs(repo)[0]
            if o.pr.number != number
            and o.branch != branch
            and any(c.sha in shas or c.subject in subjects for c in o.commits)
        ),
        None,
    )


def _list_line(
    repo: Path, base: str, entry: WorktreeEntry, entries: Sequence[WorktreeEntry]
) -> str:
    floor, ref = base, f"refs/heads/{entry.branch}"
    pr = f"PR #{entry.pr} ({entry.pr_state or 'unknown'})" if entry.pr else "no PR"
    if not _branch_exists(repo, entry.branch):
        detail = "skipped: branch is gone"
    elif (reason := _skip_reason(repo, base, entry, ref, entries)) is not None:
        detail = f"skipped: {reason}"
    else:
        count = len(_commit_shas(repo, floor, ref))
        lines = _diff_lines(repo, floor, ref)[0]
        detail = f"{count} commits, " if count > 1 else ""
        detail += f"{lines} lines"
        if lines > (limit := yappy_limits(repo, base).lines):
            detail += f" (over the {limit}-line guideline)"
    return f"{entry.branch}  {'ready' if entry.ready else 'local only'}  {pr}  {detail}"


def load_recorded() -> list[WorktreeEntry] | None:
    """Load the worktree record, or print why it cannot be read and return ``None``."""
    path = worktrees.record_path()
    try:
        with worktrees.locked(path):
            return worktrees.load_entries(path)
    except (worktrees.LockHeld, worktrees.CorruptRecord) as error:
        print(error)
        return None


def list_targets(targets: Sequence[Target]) -> int:
    """Print every recorded worktree from the record and local git, with no network calls."""
    entries = load_recorded()
    if entries is None:
        return 1
    _refs_moved()
    status = 0
    for name, repo, _ in targets:
        key = _repo_key(repo)
        if len(targets) > 1:
            print(f"[{display_name(name)}]")
        base = base_ref(repo)
        mine = [e for e in entries if e.repo == key]
        _track(repo, mine, (base,))
        unmerged = [e for e in mine if e.pr_state != "MERGED"]
        try:
            for entry in mine:
                print(_list_line(repo, base, entry, unmerged))
        except PrBodyCheckError as error:
            print(f"{name}: {error}")
            status = 1
    return status
