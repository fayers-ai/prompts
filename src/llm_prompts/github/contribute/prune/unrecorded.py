"""Delete unrecorded local branches whose work is already on the base."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
import subprocess

from ....git import worktrees
from ..commands import _git, _pr_list
from ..landed import _landed, _squashes, base_ref
from ..listing import load_recorded
from ..models import Target
from ..record import _repo_key


def _checked_out(repo: Path) -> set[str]:
    """Return the branches checked out in any worktree of ``repo``, the primary one included."""
    prefix = "branch refs/heads/"
    return {
        line.removeprefix(prefix)
        for line in _git("worktree", "list", "--porcelain", repo=repo).splitlines()
        if line.startswith(prefix)
    }


def _safe(
    repo: Path,
    base: str,
    squashes: dict[str, list[tuple[str, int]]],
    tip: str,
    branch: str,
) -> bool:
    """Whether ``branch`` has nothing the base lacks: merged, empty or squash-landed."""
    merged = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", tip, base],
        capture_output=True,
        check=False,
    )
    return merged.returncode == 0 or _landed(repo, base, squashes, branch)


def _delete(repo: Path, branch: str, tip: str) -> None:
    """Delete ``branch`` only while it still points at ``tip``."""
    _git("update-ref", "-d", f"refs/heads/{branch}", tip, repo=repo)


def _prune(
    repo: Path,
    entries: Sequence[worktrees.WorktreeEntry],
    delete: bool,
    drop: Collection[str],
) -> int:
    """Print and delete the prunable branches of one repo, and return 1 when a ``drop`` is refused or the PR list fails."""
    base = base_ref(repo)
    try:
        open_heads = {pr["headRefName"] for pr in _pr_list(repo, "open", "headRefName")}
    except Exception as error:
        print(f"Nothing deleted: could not list open PRs ({error}).")
        return 1
    key = _repo_key(repo)
    protected = (
        {e.branch for e in entries if e.repo == key}
        | _checked_out(repo)
        | open_heads
        | {base.split("/", 1)[1]}
    )
    rows = [
        row.split("\t", 1)
        for row in _git(
            "for-each-ref",
            "--sort=-committerdate",
            "--format=%(objectname)%09%(refname:short)",
            "refs/heads",
            repo=repo,
        ).splitlines()
    ]
    tips = {branch: tip for tip, branch in rows if not branch.startswith("backup/")}
    status = 0
    for branch in drop:
        if branch not in tips or branch in protected:
            print(
                f"refused: {branch} is missing, recorded, checked out, on an open PR or the base"
            )
            status = 1
    candidates = {b: t for b, t in tips.items() if b not in protected}
    squashes = _squashes(repo, base)
    check = partial(_safe, repo, base, squashes)
    with ThreadPoolExecutor() as pool:
        flags = list(pool.map(lambda item: check(item[1], item[0]), candidates.items()))
    safe = {b for b, ok in zip(candidates, flags) if ok}
    doomed = safe | {b for b in drop if b in candidates}
    if not doomed:
        print("No unrecorded branches to prune.")
        return status
    for branch in sorted(doomed):
        kind = "safe" if branch in safe else "dropped"
        if delete or branch in drop:
            _delete(repo, branch, candidates[branch])
            print(f"deleted {branch} ({kind})")
        else:
            print(f"would delete {branch} ({kind})")
    if not delete and safe - set(drop):
        print("Run again with --delete to delete them.")
    return status


def prune_unrecorded_targets(
    targets: Sequence[Target], delete: bool, drop: Collection[str] = ()
) -> int:
    """Prune each target's unrecorded branches and return the highest status."""
    entries = load_recorded()
    if entries is None:
        return 1
    status = 0
    for name, repo, _ in targets:
        if len(targets) > 1:
            print(f"[{name}]")
        status = max(status, _prune(repo, entries, delete, drop))
        if len(targets) > 1:
            print()
    return status
