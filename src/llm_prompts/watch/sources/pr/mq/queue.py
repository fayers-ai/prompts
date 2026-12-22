"""Merge queue facts of a pull request: failed runs and its last activity."""

from __future__ import annotations

import json
from operator import itemgetter
from typing import TYPE_CHECKING, Any

from llm_prompts.watch.sources.github_triage import _gh

if TYPE_CHECKING:
    from collections.abc import Callable

IDLE_SECONDS = 86400
FAILED = frozenset({"failure", "timed_out", "startup_failure"})

_ENTRY_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!){repository(owner:$owner,"
    "name:$name){pullRequest(number:$number){mergeQueueEntry{id state}}}}"
)


def entry_state(slug: str, number: int) -> str | None:
    """Read the state of the merge queue entry GitHub holds for the pull request.

    Returns:
        The ``mergeQueueEntry`` state, or None when there is no entry.
    """
    owner, name = slug.split("/", 1)
    pull = json.loads(
        _gh(
            "api",
            "graphql",
            "-f",
            f"query={_ENTRY_QUERY}",
            "-F",
            f"owner={owner}",
            "-F",
            f"name={name}",
            "-F",
            f"number={number}",
        )
        or "{}"
    )["data"]["repository"]["pullRequest"]
    entry = (pull or {}).get("mergeQueueEntry")
    return (entry.get("state") or "") if entry else None


def in_queue(slug: str, number: int) -> bool:
    """Tell whether GitHub holds a merge queue entry for the pull request.

    Returns:
        True when the pull request has a ``mergeQueueEntry``.
    """
    return entry_state(slug, number) is not None


def queue_stuck(slug: str, number: int, merged: Callable[[], bool]) -> bool:
    """Tell whether the merge queue entry is gone or cannot merge.

    Returns:
        True when its state is ``UNMERGEABLE``, or there is no entry and the
        pull request is not merged.
    """
    state = entry_state(slug, number)
    return state == "UNMERGEABLE" or (state is None and not merged())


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
