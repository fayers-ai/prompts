"""Spot merge queue removals that happened since the last poll of a pull request."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .rest import now

if TYPE_CHECKING:
    from collections.abc import Callable


class Dequeues:
    """Reports each merge queue removal newer than since or the last one seen."""

    def __init__(self, since: str | None = None) -> None:
        """Count removals after since, by default the watch start."""
        self._seen = since or now()

    def __call__(
        self, events: list[dict[str, Any]], merged: Callable[[], bool]
    ) -> bool:
        """Return whether events hold a new removal and the PR is unmerged.

        GitHub records a removal after the merge that caused it.
        """
        removed = [
            event["created_at"]
            for event in events
            if event["event"] == "removed_from_merge_queue"
            and event.get("created_at", "") > self._seen
        ]
        self._seen = max(removed, default=self._seen)
        return bool(removed) and not merged()
