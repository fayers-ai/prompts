"""Branch tips."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import Path
import subprocess
from typing import NamedTuple

from ...git import main_sync
from ...git.snapshot import Diff, read_diffs
from ...git.squash_subject import squash_pr_number
from ...git.worktrees import WorktreeEntry
from .commands import (
    _ask,
    _branch_exists,
    _commit_identity,
    _commit_shas,
    _contains,
    _git,
    _git_cached,
    _reflog,
    _refs_moved,
    _snapshot,
)
from .skip import _new_branch_pin, _skip_reason


class Tip(NamedTuple):
    """A recorded worktree's commits on its floor, oldest first, and why it is skipped, if it is."""

    entry: WorktreeEntry
    floor: str
    commits: list[str]
    skipped: str | None


def _current_ref(repo: Path, base: str, entry: WorktreeEntry) -> str | None:
    """Return the entry's recorded remote head when it fast-forwards the local branch, else the local branch, or None when the head cannot be fetched."""
    local = f"refs/heads/{entry.branch}"
    head = entry.remote_head
    if not head:
        return local
    if not _is_commit(repo, head):
        main_sync.run_git(repo, "fetch", "--quiet", base.split("/", 1)[0], head)
        _refs_moved()
        if not _is_commit(repo, head):
            return None
    return head if _contains(repo, local, head) else local


def _tips(repo: Path, base: str, entries: Sequence[WorktreeEntry]) -> list[Tip]:
    """Return each entry's commits on the base, taken from its recorded remote head when that is ahead of its local branch, skipping one whose branch went while it was read."""
    tips = [_tip(repo, base, entry, entries) for entry in entries]
    open_tips = [tip for tip in tips if tip.skipped is None]
    _prime_diffs(repo, [(base, tip.commits[-1]) for tip in open_tips])
    return [
        tip._replace(skipped=pin)
        if tip in open_tips
        and "pyproject.toml" in _diff_of(repo, tip.commits[-1], base).paths
        and (pin := _new_branch_pin(repo, base, tip.commits[-1]))
        else tip
        for tip in tips
    ]


def _tip(
    repo: Path, base: str, entry: WorktreeEntry, entries: Sequence[WorktreeEntry]
) -> Tip:
    try:
        return (
            Tip(
                entry,
                base,
                [],
                f"its remote head {entry.remote_head} could not be fetched",
            )
            if (ref := _current_ref(repo, base, entry)) is None
            else Tip(
                entry,
                base,
                _commit_shas(repo, base, ref),
                _skip_reason(repo, base, entry, ref, entries),
            )
        )
    except subprocess.CalledProcessError:
        _refs_moved()
        if _branch_exists(repo, entry.branch):
            raise
        return Tip(entry, base, [], "the branch is gone")


_diffs: dict[tuple[Path, str, str], Diff] = {}


def _prime_diffs(repo: Path, requests: Collection[tuple[str, str]]) -> None:
    """Read the diffs of ``(floor, sha)`` pairs that are not yet known, in one pass."""
    missing = {request for request in requests if (repo, *request) not in _diffs}
    for request, diff in read_diffs(repo, missing).items():
        _diffs[repo, *request] = diff


def _diff_of(repo: Path, sha: str, floor: str = "") -> Diff:
    """Return the diff of commit ``sha``, or from ``floor`` to ``sha``."""
    _prime_diffs(repo, [(floor, sha)])
    return _diffs[repo, floor, sha]


def _patch_id(repo: Path, sha: str) -> str:
    """Return the stable patch id of commit ``sha``."""
    return _diff_of(repo, sha).patch_id


def _squash_patch_id(repo: Path, squash: main_sync.Squash) -> str:
    return _diff_of(repo, squash.tip, squash.floor).patch_id


def _squash_of(
    repo: Path, floor: str, commits: Sequence[str], tip: str
) -> main_sync.Squash:
    """Return the squash of ``commits`` (oldest first) that end at ``tip`` on ``floor``."""
    snapshot = _snapshot(repo, floor)
    base = snapshot.merge_base(floor, tip) if snapshot else None
    return main_sync.Squash(
        tip, base or _git("merge-base", floor, tip, repo=repo), commits[0]
    )


def _is_commit(repo: Path, sha: str) -> bool:
    if _ask(repo, lambda snapshot: snapshot.is_commit(sha)):
        return True
    return (
        main_sync.run_git(
            repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}"
        ).returncode
        == 0
    )


def _squash_at(repo: Path, floor: str, tip: str | None) -> main_sync.Squash | None:
    """Return the squash of ``tip`` on ``floor``, or None when ``tip`` is unset, not a commit or has no commits there."""
    if tip and _is_commit(repo, tip) and (commits := _commit_shas(repo, floor, tip)):
        return _squash_of(repo, floor, commits, tip)
    return None


def _main_rows(repo: Path, base: str) -> list[list[str]]:
    """Return the sha, author time and subject of each main commit ahead of ``base``."""
    snapshot = _snapshot(repo, base)
    if snapshot and (chain := snapshot.chain(base, "main")) is not None:
        return [[c.sha, c.authored_at, c.subject] for c in chain]
    return [
        row.split("\t", 2)
        for row in _git_cached(
            repo,
            "log",
            "--no-show-signature",
            "--format=%H%x09%at%x09%s",
            f"{base}..main",
        ).splitlines()
    ]


def _squash_landed(repo: Path, base: str, number: int) -> bool:
    """Return whether ``base`` holds the squash-merge commit of PR ``number``."""
    subjects = _git(
        "log",
        "--no-show-signature",
        "--format=%s",
        "--fixed-strings",
        f"--grep=(#{number})",
        base,
        repo=repo,
    ).splitlines()
    return any(squash_pr_number(subject) == number for subject in subjects)


def _squash_landed_numbers(repo: Path, base: str) -> set[int]:
    """Return the number of every PR whose squash-merge commit ``base`` holds."""
    subjects = _git("log", "--no-show-signature", "--format=%s", base, repo=repo)
    return {
        number
        for subject in subjects.splitlines()
        if (number := squash_pr_number(subject)) is not None
    }


def _later_copies(
    repo: Path, base: str, tips: Sequence[Tip], taken: Collection[str]
) -> set[str]:
    """Return the main commits ahead of ``base`` that copy a tip's later commit.

    A copy matches by author time, subject and patch.
    """
    free = [row for row in _main_rows(repo, base) if row[0] not in taken]
    found: set[str] = set()
    for sha in (sha for tip in tips for sha in tip.commits[1:]):
        at, subject = _commit_identity(repo, sha).split("\t", 1)
        patch = _patch_id(repo, sha)
        if match := next(
            (
                row
                for row in free
                if row[1:] == [at, subject] and _patch_id(repo, row[0]) == patch
            ),
            None,
        ):
            free.remove(match)
            found.add(match[0])
    return found


def _held_by_earlier_versions(
    repo: Path, base: str, tips: Sequence[Tip]
) -> dict[str, set[str]]:
    """Map each tip's branch to the commits an earlier version of it held that neither the branch, any earlier main nor main holds.

    A branch whose current commits the snapshot lacks maps to nothing, so no copy of it is dropped.
    """
    snapshot = _snapshot(repo, base)
    if snapshot is None:
        return {}
    unheld = snapshot.reachable(
        "main", *_reflog(repo, "main"), main_sync.EARLIER_MAINS_REF
    )
    return {
        tip.entry.branch: snapshot.reachable(*_versions(repo, tip))
        - snapshot.reachable(tip.commits[-1])
        - unheld
        for tip in tips
        if tip.commits and tip.commits[-1] in snapshot.commits
    }


def _earlier_diffs(repo: Path, base: str, tips: Sequence[Tip]) -> list[tuple[str, str]]:
    """Return the ``(floor, sha)`` diffs the tips' earlier versions and last copies are compared by."""
    requests: list[tuple[str, str]] = []
    held_by = _held_by_earlier_versions(repo, base, tips)
    for tip in tips:
        requests += [("", sha) for sha in held_by.get(tip.entry.branch, ())]
        for version in (*_versions(repo, tip), tip.entry.copied_tip):
            if squash := _squash_at(repo, tip.floor, version):
                requests += [("", squash.first), (squash.floor, squash.tip)]
    return requests


def _rewritten_copies(
    repo: Path, base: str, tips: Sequence[Tip], taken: Collection[str]
) -> set[str]:
    """Return the main commits ahead of ``base`` that copy a commit an earlier version of a tip's branch held.

    A copy matches by author time, subject and the patch of that commit or of the squash of an earlier version.
    Commits that any earlier main held, or the branch still holds, are not an earlier version.
    """
    free = [row for row in _main_rows(repo, base) if row[0] not in taken]
    found: set[str] = set()
    held_by = _held_by_earlier_versions(repo, base, tips)
    for tip in tips:
        if not (held := held_by.get(tip.entry.branch)):
            continue
        past = _versions(repo, tip)
        proofs: dict[str, set[str]] = {}
        for sha in held:
            proofs.setdefault(_commit_identity(repo, sha), set()).add(
                _patch_id(repo, sha)
            )
        for earlier in past:
            commits = _commit_shas(repo, tip.floor, earlier)
            if commits and commits[0] in held:
                proofs[_commit_identity(repo, commits[0])].add(
                    _squash_patch_id(
                        repo, _squash_of(repo, tip.floor, commits, earlier)
                    )
                )
        found |= {
            sha
            for sha, at, subject in free
            if (patches := proofs.get(f"{at}\t{subject}"))
            and _patch_id(repo, sha) in patches - {""}
        }
    return found


class AmbiguousCopy(Exception):
    """Several main commits could be a branch's copy and none is shown to be it."""


def _is_copy(
    repo: Path, sha: str, squash: main_sync.Squash, whole: bool = False
) -> bool:
    """Return whether main commit ``sha`` holds the changes of ``squash``, or of its first commit unless ``whole``.

    When ``whole``, it also counts where the tip of ``squash`` holds every change of ``sha``.
    """
    patch = _patch_id(repo, sha)
    return (
        patch
        in {
            _squash_patch_id(repo, squash),
            *(() if whole else (_patch_id(repo, squash.first),)),
        }
        or main_sync.replays_to(repo, f"{sha}^", squash, sha, not whole)
        or (whole and main_sync.holds_changes(repo, squash.tip, sha))
    )


def _versions(repo: Path, tip: Tip) -> list[str]:
    """Return every version of ``tip``'s branch in its reflog, newest first."""
    return list(dict.fromkeys(_reflog(repo, f"refs/heads/{tip.entry.branch}")))


def _copied_squash(repo: Path, tip: Tip, copy: str) -> main_sync.Squash | None:
    """Return the squash ``tip``'s entry last copied into main commit ``copy``, or a version of its branch that replays cleanly into it when every such version has the same changes."""
    if tip.entry.copied_tip:
        return _squash_at(repo, tip.floor, tip.entry.copied_tip)
    squashes = {
        _squash_patch_id(repo, squash): squash
        for version in _versions(repo, tip)
        if (squash := _squash_at(repo, tip.floor, version))
        and main_sync.replays_to(repo, f"{copy}^", squash, copy, False)
    }
    return next(iter(squashes.values())) if len(squashes) == 1 else None


def _paths(repo: Path, sha: str, floor: str = "") -> frozenset[str]:
    """Return the files changed by commit ``sha``, or between ``floor`` and ``sha``."""
    return _diff_of(repo, sha, floor).paths
