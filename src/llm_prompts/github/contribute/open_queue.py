"""Branches whose ``contribute open`` the open-PR limit refused, kept until the count drops."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, NamedTuple

from ...git import worktrees
from ...tools.auto_update import lock_wait

if TYPE_CHECKING:
    from pathlib import Path


class QueuedOpen(NamedTuple):
    """One refused open: what ``contribute open`` needs to run it again."""

    slug: str
    checkout: str
    branch: str
    why: str
    title: str | None
    closes: tuple[int | str, ...]


def queue_path() -> Path:
    """Return the queue file, beside the worktree record."""
    return worktrees.record_path().with_name("contribute-open-queue.json")


def load() -> list[QueuedOpen]:
    """Return the queued opens in record order, none when the file is missing or unreadable."""
    try:
        data = json.loads(queue_path().read_text())
        return [
            QueuedOpen(
                item["slug"],
                item["checkout"],
                item["branch"],
                item["why"],
                item["title"],
                tuple(item["closes"]),
            )
            for item in data
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _save(items: list[QueuedOpen]) -> None:
    path = queue_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([item._asdict() for item in items], indent=2))


def enqueue(item: QueuedOpen) -> None:
    """Append ``item``, replacing an earlier entry for the same checkout and branch in place."""
    with worktrees.locked(queue_path(), lock_wait()):
        items = load()
        for index, old in enumerate(items):
            if (old.checkout, old.branch) == (item.checkout, item.branch):
                items[index] = item
                break
        else:
            items.append(item)
        _save(items)


def remove(item: QueuedOpen) -> None:
    """Drop ``item`` from the queue."""
    with worktrees.locked(queue_path(), lock_wait()):
        _save(
            [
                old
                for old in load()
                if (old.checkout, old.branch) != (item.checkout, item.branch)
            ]
        )
