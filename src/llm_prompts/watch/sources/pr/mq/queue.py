"""Merge queue facts of a pull request: failed runs and its last activity."""

from __future__ import annotations

from operator import itemgetter
from typing import Any

IDLE_SECONDS = 86400
FAILED = frozenset({"failure", "timed_out", "startup_failure"})


def queue_failed(runs: list[dict[str, Any]], number: int, since: str = "") -> bool:
    """Tell whether the newest merge-group branch has a failed workflow.

    Only runs created at or after `since`, the latest enqueue time, count.

    Returns:
        True when the latest run of any workflow on it failed.
    """
    own = sorted(
        (
            run
            for run in runs
            if f"/pr-{number}-" in (run.get("head_branch") or "")
            and run["created_at"] >= since
        ),
        key=itemgetter("created_at"),
    )
    if not own:
        return False
    latest = {
        run["name"]: run for run in own if run["head_branch"] == own[-1]["head_branch"]
    }
    return any(run["conclusion"] in FAILED for run in latest.values())


def last_activity(
    pull: dict[str, Any], events: list[dict[str, Any]], checked_at: str
) -> str:
    """Find the newest of the pull request update, queue events and checks.

    Returns:
        The newest UTC time as text.
    """
    return max(
        [
            pull.get("updated_at") or "",
            checked_at,
            *(event.get("created_at") or "" for event in events),
        ]
    )
