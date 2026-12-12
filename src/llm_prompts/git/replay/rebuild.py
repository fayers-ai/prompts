"""Rebuild a local main onto its upstream with its local commits replayed."""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Callable, Collection, Mapping, Sequence
from difflib import SequenceMatcher
from itertools import takewhile
from pathlib import Path
from typing import NamedTuple

from ...tools.setup import GIT_TIMEOUT
from .. import graceful
from .resolution import drop_resolve_worktree, record_resolution
from ..main_sync import (
    _MERGE_FILE_MAX_CONFLICTS,
    LocalCommit,
    Squash,
    SyncResult,
    _Bail,
    _changed_paths,
    _Conflict,
    _earlier_main,
    _local_commits,
    _merge_tree,
    _operation_in_progress,
    _read,
    _replay,
    _save_refs,
    _ReplayConflict,
    _Stopped,
    holds_changes,
    _index_locked,
    resolve_worktree,
    run_git,
)


def _lost_paths(repo: Path, tip: str, sha: str, kept: Collection[str]) -> list[str]:
    """Return the paths where commit ``sha`` has changes that ``tip`` lacks, counting a clash in a ``kept`` path as replaced."""
    result = run_git(
        repo,
        "merge-tree",
        "--write-tree",
        "--name-only",
        f"--merge-base={sha}^",
        tip,
        sha,
    )
    if result.returncode not in (0, 1):
        raise _Bail(
            result.stderr.strip() or f"git merge-tree exited {result.returncode}"
        )
    tree, *rest = result.stdout.splitlines()
    clashes = set(takewhile(bool, rest)) if result.returncode else set()
    return sorted(
        {path for path in _changed_paths(repo, tip, tree) if path not in clashes}
        | (clashes - set(kept))
    )


def _git_bytes(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    try:
        return graceful.run(["git", "-C", str(repo), *args], timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired as expired:
        raise _Bail(f"git {args[0]} timed out") from expired


def _blob(repo: Path, rev: str, path: str) -> bytes | None:
    result = _git_bytes(repo, "show", f"{rev}:{path}")
    return result.stdout if result.returncode == 0 else None


def _merge_file(
    repo: Path, ours: bytes, base: bytes, theirs: bytes
) -> tuple[bool, bytes]:
    """Return whether merging ``theirs`` into ``ours`` from ``base`` is clean, and the merged content."""
    with tempfile.TemporaryDirectory() as parent:
        files = [Path(parent) / name for name in ("ours", "base", "theirs")]
        for file, content in zip(files, (ours, base, theirs), strict=True):
            file.write_bytes(content)
        result = _git_bytes(repo, "merge-file", "-p", *map(str, files))
    if result.returncode > _MERGE_FILE_MAX_CONFLICTS:
        raise _Bail(
            result.stderr.decode(errors="replace").strip() or "git merge-file failed"
        )
    return result.returncode == 0, result.stdout


def _blocks_lacked(
    repo: Path, sha: str, path: str, head: str, tip: str, kept: bool
) -> bool:
    """Return whether ``head`` lacks, without a clash, each block of changed lines of commit ``sha`` in ``path`` that ``tip`` lacks.

    A clash with ``tip`` counts as held when ``kept``. An added, deleted or binary file is one block.
    """
    numstat = _read(
        repo, "diff", "--numstat", "--no-renames", f"{sha}^", sha, "--", path
    )
    if numstat.startswith("-\t"):
        return True
    old, new = _blob(repo, f"{sha}^", path), _blob(repo, sha, path)
    if old is None or new is None:
        return True
    head_text, tip_text = _blob(repo, head, path) or b"", _blob(repo, tip, path) or b""
    before, after = old.split(b"\n"), new.split(b"\n")
    matcher = SequenceMatcher(None, before, after, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        block = b"\n".join([*before[:i1], *after[j1:j2], *before[i2:]])
        clean, merged = _merge_file(repo, tip_text, old, block)
        if merged == tip_text if clean else kept:
            continue
        clean, merged = _merge_file(repo, head_text, old, block)
        if not clean or merged == head_text:
            return False
    return True


def _replay_locals(
    repo: Path,
    merge_base: str,
    tip: str,
    substitutions: Mapping[str, Squash],
    drops: Collection[str],
    copies: Mapping[str, str],
    landed: Collection[str],
    guarded: Collection[str],
    keep: Path | None,
) -> tuple[str, int, list[str], dict[str, Squash | None]]:
    """Replay the local commits after ``merge_base`` onto ``tip``, and return the new tip, the replayed count, the copied squash firsts and the commits left out."""
    replayed = 0
    copied: list[str] = []
    removed: dict[str, Squash | None] = {}
    untouched = tip == merge_base
    for commit in _local_commits(repo, merge_base):
        squash = substitutions.get(commit.sha)
        dropped = commit.sha in drops or (
            commit.sha in landed and holds_changes(repo, tip, commit.sha)
        )
        if squash is None and not dropped and untouched:
            tip = commit.sha
            continue
        untouched = False
        if dropped:
            removed[commit.sha] = None
            continue
        new_tip = _replay(
            repo,
            tip,
            commit,
            squash,
            "main" if commit.sha in copies else "upstream",
            keep,
            commit.sha not in guarded,
        )
        if squash:
            removed[commit.sha] = squash
            if new_tip != tip:
                copied.append(squash.first)
        replayed += new_tip != tip
        tip = new_tip
    return tip, replayed, copied, removed


class _Additions(NamedTuple):
    tip: str
    replayed: int
    copied: list[str]
    placed: dict[str, Squash]
    skipped: list[str]
    waiting: list[str]


def _replay_additions(
    repo: Path,
    tip: str,
    additions: Sequence[Squash],
    guarded: Collection[str],
    keep: Path | None,
    work: Path,
) -> _Additions:
    """Replay each addition onto ``tip``, leaving out those whose replay conflicts and are not guarded."""
    replayed = 0
    copied: list[str] = []
    placed: dict[str, Squash] = {}
    skipped: list[str] = []
    waiting: list[str] = []
    for squash in additions:
        subject = _read(repo, "log", "-1", "--format=%s", squash.first).strip()
        try:
            new_tip = _replay(
                repo,
                tip,
                LocalCommit(squash.first, "", subject),
                squash,
                "main",
                keep,
                squash.first not in guarded,
            )
        except _ReplayConflict as conflict:
            if squash.first in guarded:
                raise
            skipped.append(squash.first)
            waiting.append(
                str(conflict)
                if isinstance(conflict, _Stopped)
                else f"{conflict}; it waits on {work}"
            )
            keep = None
            continue
        placed[squash.first] = squash
        if new_tip != tip:
            copied.append(squash.first)
        replayed += new_tip != tip
        tip = new_tip
    return _Additions(tip, replayed, copied, placed, skipped, waiting)


def _own_paths(
    repo: Path, sha: str, prior: Squash, replacement: Squash | None, lost: list[str]
) -> set[str]:
    """Return the lost paths that the ``earlier`` squash or the replacement of ``sha`` changes."""
    try:
        replay = _merge_tree(repo, prior.floor, f"{sha}^", prior.tip)
    except _Conflict:
        replay = None
    own = (
        set(_changed_paths(repo, f"{sha}^", replay))
        - set(_changed_paths(repo, sha, replay))
        if replay
        else set()
    )
    if replacement:
        own |= {
            path
            for commit in _read(
                repo,
                "rev-list",
                f"{replacement.floor}..{replacement.tip}",
                "--",
                *lost,
            ).split()
            for path in set(lost) - set(_lost_paths(repo, commit, sha, ()))
        }
    return own


def _lost_changes(
    repo: Path,
    sha: str,
    replacement: Squash | None,
    replacements: Sequence[Squash],
    head: str,
    tip: str,
    guarded: Collection[str],
    prior: Squash | None,
) -> list[str]:
    """Return the paths where changes of the left-out commit ``sha`` are missing from ``tip``."""
    kept = (
        set()
        if sha in guarded
        else {
            path
            for squash in ([replacement] if replacement else replacements)
            for path in _changed_paths(repo, squash.floor, squash.tip)
        }
    )
    lost = _lost_paths(repo, tip, sha, kept)
    if lost:
        lacked = _lost_paths(repo, head, sha, _changed_paths(repo, f"{sha}^", sha))
        lost = [
            path
            for path in lost
            if path not in lacked
            or not _blocks_lacked(repo, sha, path, head, tip, path in kept)
        ]
    if lost and prior:
        own = _own_paths(repo, sha, prior, replacement, lost)
        lost = [path for path in lost if path not in own]
    return lost


def _check_dropped(
    repo: Path,
    head: str,
    tip: str,
    removed: Mapping[str, Squash | None],
    placed: Mapping[str, Squash],
    copies: Mapping[str, str],
    guarded: Collection[str],
    earlier: Mapping[str, Squash],
) -> None:
    """Raise ``_Bail`` where a left-out or replaced commit has changes its replacement drops."""
    replacements = [s for s in removed.values() if s] + list(placed.values())
    for sha, replacement in removed.items():
        if (
            replacement is None
            and sha in copies
            and (replacement := placed.get(copies[sha])) is None
        ):
            continue
        if _read(repo, "for-each-ref", "--count=1", "--contains", sha, "refs/remotes"):
            continue
        lost = _lost_changes(
            repo,
            sha,
            replacement,
            replacements,
            head,
            tip,
            guarded,
            earlier.get(sha),
        )
        if lost:
            raise _Bail(
                f"local commit {sha[:12]} has changes in {', '.join(lost)}"
                " that its replacement drops"
            )


def _move_main(
    repo: Path, head: str, tip: str, result: SyncResult, replayed: int
) -> SyncResult:
    """Reset main to the rebuilt ``tip`` and return ``result``, or a failed result."""
    if tip == head:
        if not result.skipped:
            drop_resolve_worktree(repo, tip)
        return result
    saved = _save_refs(repo, _earlier_main(repo, head))
    if saved.returncode != 0:
        return SyncResult("failed", detail=saved.stderr.strip())
    reset = run_git(repo, "reset", "--keep", tip)
    if reset.returncode != 0:
        return SyncResult("failed", detail=reset.stderr.strip())
    if not result.skipped:
        drop_resolve_worktree(repo, tip)
    return result._replace(replayed=replayed)


def rebuild_local(
    repo: Path,
    base: str,
    substitutions: Mapping[str, Squash],
    drops: Collection[str],
    copies: Mapping[str, str],
    additions: Sequence[Squash],
    landed: Collection[str] = (),
    exact: Collection[str] = (),
    earlier: Mapping[str, Squash] | None = None,
) -> SyncResult:
    """Move local main onto ``base`` with its local commits replayed, some swapped for squashes or dropped, plus new squashes.

    An addition whose replay conflicts with no recorded resolution is left out of main and the rest replay. Any other such replay stops the rebuild. Either leaves its merge in ``resolve_worktree``. The next rebuild records the hand resolution staged there with git rerere, and stores its whole tree for that merge, which it replays onto main. The worktree stays until main holds its resolution, or while its conflicts are unresolved until the rebuild replays its merge no more, and a rebuild stops while it holds changes that are not staged.

    Args:
        repo: The local clone, on its main branch.
        base: The ref local commits are counted from.
        substitutions: Local commit sha to the squash that replaces it.
        drops: Local commit shas to leave out.
        copies: Local commit sha of each known copy of a worktree branch to the first commit of that branch.
        additions: Squashes to replay on top, in order.
        landed: Local commit shas to leave out where their changes are already on the commits replayed before them.
        exact: Local commit shas that copy merged branches.
        earlier: Local commit sha of a copy that only one worktree branch claims to the squash of that branch it was copied from.

    ``landed`` and ``exact`` commits, and the squashes that replace them, replay without recorded hand resolutions, and a conflict of one fails the rebuild.
    Every change of an unpublished commit left out or replaced must be on the new main, unless it is not a ``landed`` or ``exact`` commit and clashes with a change in a file its replacement changes, or it is in a file its ``earlier`` squash, replayed on the commit's parent, changes to the content the commit holds, or the main being rebuilt already lacks that block of changed lines without a clash, or, for a commit with an ``earlier`` squash, a commit of its replacement held it, or main is left untouched.

    Returns:
        ``rebuilt`` with the count of replayed commits and the first commit of each squash replayed into a new commit, ``stopped`` with the first commit of each ``skipped`` addition when main is rebuilt without them, ``stopped`` at a conflict waiting for its hand resolution, or a failed result. Both rebuilt kinds carry ``notes`` on dropped resolve worktrees. Neither of the last two changes main.
    """
    if (operation := _operation_in_progress(repo)) is not None:
        return SyncResult("failed", detail=f"a {operation} is in progress")
    if locked := _index_locked(repo):
        return locked
    try:
        branch = _read(repo, "symbolic-ref", "--short", "-q", "HEAD").strip()
        if branch != "main":
            raise _Bail(f"{repo} has {branch or 'no branch'} checked out, not main")
        merge_base = _read(repo, "merge-base", "HEAD", base).strip()
        recorded = record_resolution(
            repo,
            [
                *(squash.tip for squash in (*substitutions.values(), *additions)),
                *(commit.sha for commit in _local_commits(repo, merge_base)),
            ],
        )
        work = resolve_worktree(repo)
        keep = None if recorded.held else work
        head, tip = _read(repo, "rev-parse", "HEAD", base).split()
        guarded = {*landed, *exact, *(copies[sha] for sha in exact if sha in copies)}
        tip, replayed, copied, removed = _replay_locals(
            repo, merge_base, tip, substitutions, drops, copies, landed, guarded, keep
        )
        added = _replay_additions(repo, tip, additions, guarded, keep, work)
        tip, copied = added.tip, [*copied, *added.copied]
        replayed += added.replayed
        skipped, waiting = added.skipped, added.waiting
        _check_dropped(
            repo, head, tip, removed, added.placed, copies, guarded, earlier or {}
        )
        result = SyncResult(
            "stopped" if skipped else "rebuilt",
            detail="; ".join(waiting),
            copied=tuple(copied),
            skipped=tuple(skipped),
            notes=recorded.notes,
        )
        return _move_main(repo, head, tip, result, replayed)
    except _Stopped as stopped:
        return SyncResult("stopped", detail=f"main left untouched: {stopped}")
    except _Bail as bail:
        return SyncResult("failed", detail=f"main left untouched: {bail}")


def report(result: SyncResult, fail_stopped: bool, say: Callable[[str], object]) -> int:
    """Say the notes of a rebuild and the copies it left out, and return 1 where a left-out copy fails the run."""
    for note in result.notes:
        say(note)
    if result.skipped:
        say(f"left some copies out of main: {result.detail}")
    return int(bool(result.skipped) and fail_stopped)
