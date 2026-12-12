"""Find recorded worktree copies in main."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from ...git import main_sync
from .commands import _commit_identity, _commit_shas
from .tips import (
    AmbiguousCopy,
    Tip,
    _copied_squash,
    _earlier_diffs,
    _is_copy,
    _later_copies,
    _main_rows,
    _patch_id,
    _paths,
    _prime_diffs,
    _rewritten_copies,
    _squash_at,
    _squash_of,
    _squash_patch_id,
    _versions,
)


def _earlier_patches(repo: Path, tip: Tip) -> set[str]:
    """Return the patch ids of every version of ``tip``'s branch and of each version's first commit."""
    patches: set[str] = set()
    for version in _versions(repo, tip):
        if commits := _commit_shas(repo, tip.floor, version):
            patches |= {
                _squash_patch_id(repo, _squash_of(repo, tip.floor, commits, version)),
                _patch_id(repo, commits[0]),
            }
    return patches - {""}


def _proven_rows(
    repo: Path,
    base: str,
    tip: Tip,
    squash: main_sync.Squash,
    matches: list[list[str]],
    last: main_sync.Squash | None,
    whole: bool,
) -> list[list[str]]:
    proven = [
        row
        for row in matches
        if _is_copy(repo, row[0], squash, whole)
        or (
            not whole
            and (
                (last and _is_copy(repo, row[0], last))
                or _patch_id(repo, row[0]) in _earlier_patches(repo, tip)
            )
        )
    ]
    if whole and not proven and last and len(matches) > 1:
        full = [
            row
            for row in matches
            if _patch_id(repo, row[0]) == _squash_patch_id(repo, last)
            or main_sync.replays_to(repo, f"{row[0]}^", last, row[0], False)
        ]
        if len(full) == 1 and all(
            main_sync.holds_changes(repo, base, row[0])
            for row in matches
            if row is not full[0]
        ):
            proven = full
    return proven


def _copy_unsaved(
    repo: Path,
    squashes: Sequence[main_sync.Squash],
    reserved: Mapping[str, str],
    free: list[list[str]],
    found: dict[str, str],
) -> None:
    """Match the squashes with no saved copy by identity, then by patch."""
    for squash in squashes:
        if squash.tip in found:
            continue
        saved = _commit_identity(repo, squash.first)
        identity = saved.split("\t", 1)
        if match := next(
            (
                row
                for row in free
                if row[1:] == identity
                and _is_copy(repo, row[0], squash, saved in reserved)
            ),
            None,
        ):
            free.remove(match)
            found[squash.tip] = match[0]
    for squash in squashes:
        if squash.tip in found or not free:
            continue
        patch = _squash_patch_id(repo, squash)
        if match := next(
            (row for row in free if _patch_id(repo, row[0]) == patch),
            None,
        ):
            free.remove(match)
            found[squash.tip] = match[0]


def _copies_of(
    repo: Path,
    base: str,
    tips: Sequence[Tip],
    squashes: Sequence[main_sync.Squash],
    reserved: Mapping[str, str],
) -> tuple[dict[str, str], set[str]]:
    """Map each squash's tip to its copy on main ahead of ``base``, and return the extra copies to drop.

    A copy matches by the identity saved when it was copied, else by its first
    commit's author time and subject.
    A sole match of the saved identity that touches the squash's files is the copy, since a hand resolution may have changed it.
    Every other match that touches those files is an extra copy, such as a top-up, when the squash holds all its changes or its patch is of an earlier version of the branch.
    Otherwise it must hold the changes of the squash, of its first commit, of the squash last copied, or of an earlier version of the branch.
    A copy with a ``reserved`` identity, mapped to the merged branch it copies, must hold all the changes of the squash, or the squash must hold all of its changes.
    Else it may be the one main commit with that identity that replays the squash last copied, when ``base`` holds the changes of every other.
    Neither a sole match nor an extra copy counts for a ``reserved`` identity.
    Else it matches by the patch of the squash.

    Raises:
        AmbiguousCopy: Several main commits have a saved identity, none holds changes of the branch and one does not touch its files,
            or a branch was copied with a ``reserved`` identity and no main commit with it is its copy.
    """
    free = _main_rows(repo, base)
    found: dict[str, str] = {}
    extra: set[str] = set()
    for tip, squash in zip(tips, squashes, strict=True):
        if not (saved := tip.entry.copied):
            continue
        identity = saved.split("\t", 1)
        matches = [row for row in free if row[1:] == identity]
        last = _squash_at(repo, tip.floor, tip.entry.copied_tip)
        whole = saved in reserved
        proven = _proven_rows(repo, base, tip, squash, matches, last, whole)
        touching = (
            []
            if whole
            else [
                row
                for row in matches
                if _paths(repo, row[0]) & _paths(repo, squash.tip, squash.floor)
            ]
        )
        if matches and not proven and whole:
            raise AmbiguousCopy(
                f"{tip.entry.branch} and merged {reserved[saved]} both have changes"
                f" in main commit {identity[1]!r}; separate them by hand"
            )
        if len(matches) > 1 and not proven and len(touching) < len(matches):
            raise AmbiguousCopy(
                f"several main commits match {identity[1]!r} and none is its copy"
            )
        if copy := proven or touching[:1]:
            free = [row for row in free if row != copy[0] and row not in touching]
            found[squash.tip] = copy[0][0]
            extra |= {
                row[0]
                for row in touching
                if row != copy[0]
                and (
                    _is_copy(repo, row[0], squash, True)
                    or _patch_id(repo, row[0]) in _earlier_patches(repo, tip)
                )
            }
    _copy_unsaved(repo, squashes, reserved, free, found)
    return found, extra


def _held_copies(
    repo: Path, base: str, tips: Sequence[Tip], copies: Collection[str]
) -> dict[str, str]:
    """Map the main copy of each skipped tip, found by its saved identity, to itself."""
    rows = [row for row in _main_rows(repo, base) if row[0] not in copies]
    return {
        row[0]: row[0]
        for tip in tips
        if tip.skipped is not None and tip.entry.copied
        for row in rows
        if "\t".join(row[1:]) == tip.entry.copied
    }


def _main_changes(
    repo: Path,
    base: str,
    tips: Sequence[Tip],
    landed: Collection[str],
    reserved: Mapping[str, str],
    claimed: Collection[str],
) -> tuple[
    dict[str, main_sync.Squash],
    set[str],
    dict[str, str],
    list[main_sync.Squash],
    set[str],
    dict[str, main_sync.Squash],
]:
    """Return the main commits to swap for newer squashes, the main commits to drop, the first commit each copy on main stands for, the squashes to replay on top, the copies of merged PRs and the squash last copied into each copy whose identity appears once in ``claimed``, the copied identities of every kept record.

    A changed squash replaces its copy in place.
    Main commits copied from earlier versions of a branch's history are dropped.
    The copies of merged PRs are the main commits with a ``landed`` identity.
    A main commit with a ``reserved`` identity, mapped to the merged branch it copies, is a branch's copy only when it holds all the changes of the branch, and never a copy of a later or earlier commit.
    """
    swaps: dict[str, main_sync.Squash] = {}
    adds: list[main_sync.Squash] = []
    squashes = [_squash_of(repo, t.floor, t.commits, t.commits[-1]) for t in tips]
    _prime_diffs(
        repo,
        [
            *(("", row[0]) for row in _main_rows(repo, base)),
            *(("", sha) for tip in tips for sha in tip.commits),
            *((squash.floor, squash.tip) for squash in squashes),
            *_earlier_diffs(repo, base, tips),
        ],
    )
    found, extra = _copies_of(repo, base, tips, squashes, reserved)
    copies = {found[s.tip]: s.first for s in squashes if s.tip in found}
    rows = _main_rows(repo, base)
    for squash in squashes:
        copy = found.get(squash.tip)
        if copy is None:
            adds.append(squash)
        elif _commit_identity(repo, copy) != _commit_identity(repo, squash.first) or (
            _patch_id(repo, copy) != _squash_patch_id(repo, squash)
            and not main_sync.replays_to(repo, f"{copy}^", squash, copy)
        ):
            swaps[copy] = squash
    kept = {
        *found.values(),
        *(row[0] for row in rows if "\t".join(row[1:]) in reserved),
    }
    later = _later_copies(repo, base, tips, kept)
    taken = {*kept, *later, *extra}
    merged: set[str] = set()
    for identity in landed:
        at, subject = identity.split("\t", 1)
        matches = [
            sha
            for sha, row_at, row_subject in rows
            if (row_at, row_subject) == (at, subject) and sha not in found.values()
        ]
        proven = [sha for sha in matches if main_sync.holds_changes(repo, base, sha)]
        if len(matches) > 1 and not proven:
            raise AmbiguousCopy(
                f"several main commits match {subject!r} and none is its copy"
            )
        merged.update(matches)
    claims = Counter(claimed)
    owned = Counter("\t".join(row[1:]) for row in rows)
    earlier = {
        found[s.tip]: last
        for s, t in zip(squashes, tips, strict=True)
        if s.tip in found
        and (saved := t.entry.copied)
        and claims[saved] == owned[saved] == 1
        and _commit_identity(repo, found[s.tip]) == saved
        and (last := _copied_squash(repo, t, found[s.tip]))
    }
    return (
        swaps,
        later | extra | _rewritten_copies(repo, base, tips, taken),
        copies,
        adds,
        merged,
        earlier,
    )
