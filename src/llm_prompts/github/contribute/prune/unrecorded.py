"""Delete unrecorded local branches whose work is already on the base."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
import subprocess

from llm_prompts.common.cli.display_name import display_name

from ....git import worktrees
from ..commands import _git, _pr_list
from ..landed import _landed, _squashes, base_ref
from ..listing import load_recorded
from ..models import Target
from ..record import _repo_key


def _operation_branch(path: Path) -> str | None:
    """Return the branch a detached worktree at ``path`` is rebasing or bisecting, if any."""
    try:
        gitdir = Path(_git("rev-parse", "--absolute-git-dir", repo=path))
    except (subprocess.CalledProcessError, OSError):
        return None
    for name in ("rebase-merge/head-name", "rebase-apply/head-name", "BISECT_START"):
        try:
            value = (gitdir / name).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value.removeprefix("refs/heads/")
    return None


def _worktree_paths(repo: Path) -> tuple[Path, dict[str, Path], set[str]]:
    """Return the primary worktree path, the path of each branch's worktree and the branches detached worktrees are working on.

    A branch checked out in several worktrees counts as busy, as only one path is kept for it.
    """
    paths: dict[str, Path] = {}
    busy: set[str] = set()
    current: Path | None = None
    primary: Path | None = None
    for line in _git("worktree", "list", "--porcelain", repo=repo).splitlines():
        if line.startswith("worktree "):
            current = Path(line.removeprefix("worktree "))
            primary = primary or current
        elif line.startswith("branch refs/heads/") and current is not None:
            name = line.removeprefix("branch refs/heads/")
            if name in paths:
                busy.add(name)
            paths[name] = current
        elif (
            line == "detached"
            and current is not None
            and (branch := _operation_branch(current))
        ):
            busy.add(branch)
    return primary or repo, paths, busy


def _inside(path: Path, other: Path) -> bool:
    """Whether ``other`` is ``path`` or below it."""
    return (
        path.resolve() == other.resolve() or path.resolve() in other.resolve().parents
    )


def _clean(path: Path) -> bool:
    """Whether the worktree at ``path`` exists and has no uncommitted, untracked, ignored or hidden-edit files."""
    if not path.is_dir():
        return False
    try:
        if _git("status", "--porcelain", "--ignored", repo=path).strip():
            return False
        listing = _git("ls-files", "-v", repo=path).splitlines()
        return not any(line[:1] in ("h", "S", "s") for line in listing)
    except subprocess.CalledProcessError:
        return False


def _release(repo: Path, branch: str, tip: str, path: Path) -> str | None:
    """Save ``tip`` under ``backup/<branch>`` and remove the worktree at ``path``, and return the failure or None."""
    ref = f"refs/heads/backup/{branch}"
    try:
        _git("update-ref", ref, tip, "0" * len(tip), repo=repo)
    except subprocess.CalledProcessError as error:
        held = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", "-q", ref],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        if not held:
            return f"could not save backup/{branch} ({(error.stderr or '').strip()})"
        if held != tip:
            return f"backup/{branch} already holds other work"
        return _remove(repo, path, None)
    return _remove(repo, path, (ref, tip))


def _remove(repo: Path, path: Path, undo: tuple[str, str] | None) -> str | None:
    """Remove the worktree at ``path``, and drop the new backup ``undo`` when that fails."""
    try:
        _git("worktree", "remove", str(path), repo=repo)
    except subprocess.CalledProcessError as error:
        if undo:
            _git("update-ref", "-d", undo[0], undo[1], repo=repo)
        return f"could not remove the worktree {path} ({(error.stderr or '').strip()})"
    return None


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
    primary, wt_paths, busy = _worktree_paths(repo)
    here = (Path.cwd(), repo)
    removable = {
        b
        for b, path in wt_paths.items()
        if path != primary
        and b in drop
        and b not in busy
        and not any(_inside(path, spot) for spot in here)
        and _clean(path)
    }
    protected = (
        {e.branch for e in entries if e.repo == key}
        | (set(wt_paths) - removable)
        | busy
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
                f"refused: {branch} is missing, recorded, on an open PR or the base, checked out in the primary or the current worktree, mid rebase or bisect, or in a worktree that is dirty, has ignored files or hidden edits, is missing or is one of several worktrees on the branch"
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
            failure = (
                _release(repo, branch, candidates[branch], wt_paths[branch])
                if branch in removable
                else None
            )
            if failure:
                print(f"refused: {branch}: {failure}")
                status = 1
                continue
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
            print(f"[{display_name(name)}]")
        status = max(status, _prune(repo, entries, delete, drop))
        if len(targets) > 1:
            print()
    return status
