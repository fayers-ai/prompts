"""Cache of git objects read by full sha, so a rebuild reads each one once."""

from __future__ import annotations

from collections.abc import Callable
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

Read = Callable[..., str]
Author = tuple[str, str, str, str]

_FULL_REV = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\^?")
_AUTHORS: dict[tuple[Path, str], Author] = {}
_OBJECTS: dict[tuple[Path, str], str] = {}
_TREES: dict[tuple[Path, str], str] = {}


def remember_commit(repo: Path, sha: str, author: Author | None = None) -> None:
    """Record that ``sha`` is a commit, with its author where known."""
    _OBJECTS[repo, sha] = f"{sha} commit"
    if author is not None:
        _AUTHORS[repo, sha] = author


def author_of(read: Read, repo: Path, source: str) -> Author:
    """Return the author name, email, date and message of ``source``."""
    if (repo, source) in _AUTHORS:
        return _AUTHORS[repo, source]
    name, email, date, message = read(
        repo, "log", "-1", "--format=%an%x00%ae%x00%aI%x00%B", source
    ).split("\x00", 3)
    if _FULL_REV.fullmatch(source):
        _AUTHORS[repo, source] = (name, email, date, message)
    return name, email, date, message


def trees(read: Read, repo: Path, *revs: str) -> list[str]:
    """Return the tree of each of ``revs``, reading only unknown full shas."""
    missing = [
        rev
        for rev in dict.fromkeys(revs)
        if (repo, rev) not in _TREES or not _FULL_REV.fullmatch(rev)
    ]
    if missing:
        found = dict(
            zip(
                missing,
                read(
                    repo, "rev-parse", *(f"{rev}^{{tree}}" for rev in missing)
                ).split(),
                strict=True,
            )
        )
        for rev, tree in found.items():
            if _FULL_REV.fullmatch(rev):
                _TREES[repo, rev] = tree
    else:
        found = {}
    return [found.get(rev) or _TREES[repo, rev] for rev in revs]


def objects(read: Read, repo: Path, *revs: str) -> list[str]:
    """Return the ``<sha> <type>`` row of each of ``revs``, as ``trees`` does."""
    missing = [
        rev
        for rev in dict.fromkeys(revs)
        if (repo, rev) not in _OBJECTS or not _FULL_REV.fullmatch(rev)
    ]
    found: dict[str, str] = {}
    if missing:
        rows = read(
            repo,
            "cat-file",
            "--batch-check=%(objectname) %(objecttype)",
            input="".join(f"{rev}\n" for rev in missing),
        ).splitlines()
        found = dict(zip(missing, rows, strict=True))
        for rev, row in found.items():
            if _FULL_REV.fullmatch(rev) and not row.endswith(" missing"):
                _OBJECTS[repo, rev] = row
    return [found.get(rev) or _OBJECTS[repo, rev] for rev in revs]
