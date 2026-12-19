"""Plan the dates of parent issues from the dates of their open sub-issues."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from llm_prompts.issues.remote.values import START_FIELD, TARGET_FIELD, stored

if TYPE_CHECKING:
    from collections.abc import Callable

Key = tuple[str, int]
Dates = tuple[str | None, str | None]


def stored_dates(sub: dict[str, Any]) -> Dates:
    """Return the stored Start date and Target date of a sub-issue node."""
    nodes = sub["issueFieldValues"]["nodes"]
    return (
        stored(nodes, START_FIELD).get("value"),
        stored(nodes, TARGET_FIELD).get("value"),
    )


def open_subs(node: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the open sub-issue nodes of an issue node."""
    return [
        s for s in node.get("subIssues", {}).get("nodes", []) if s["state"] == "OPEN"
    ]


def has_open_subs(node: dict[str, Any]) -> bool:
    """Return True where the issue has an open sub-issue."""
    return bool(open_subs(node))


def key_of(sub: dict[str, Any]) -> Key | None:
    """Return the repo and number of a sub-issue node, or None where unread."""
    repo = (sub.get("repository") or {}).get("nameWithOwner")
    number = sub.get("number")
    return (repo, number) if repo and number else None


def derivable(
    parents: dict[Key, list[dict[str, Any]]],
    ranked: set[Key],
    stored: Callable[[dict[str, Any]], Dates],
) -> set[Key]:
    """Return the parents that have at least one open sub-issue with a date."""
    memo: dict[Key, bool] = {}

    def has_date(sub: dict[str, Any]) -> bool:
        key = key_of(sub)
        if key in parents:
            return known(key)
        return key in ranked or stored(sub)[1] is not None

    def known(key: Key) -> bool:
        if key not in memo:
            memo[key] = False  # Guards against a cycle.
            memo[key] = any(has_date(s) for s in parents[key])
        return memo[key]

    return {key for key in parents if known(key)}


def derive(
    parents: dict[Key, list[dict[str, Any]]],
    chosen: set[Key],
    leaf: Callable[[Key], Dates],
    stored: Callable[[dict[str, Any]], Dates],
) -> dict[Key, Dates]:
    """Return the earliest Start date and latest Target date of each parent.

    Sub-issues resolve bottom-up: a parent sub-issue contributes its own result.
    A sub-issue ranked this run gives its planned dates, else its stored ones.
    """
    done: dict[Key, Dates] = {}

    def dates_of(sub: dict[str, Any], seen: frozenset[Key]) -> Dates:
        key = key_of(sub)
        if key in chosen and key not in seen:
            return resolve(key, seen)
        if key is not None and key not in parents:
            planned = leaf(key)
            if planned != (None, None):
                return planned
        return stored(sub)

    def resolve(key: Key, seen: frozenset[Key]) -> Dates:
        if key not in done:
            found = [dates_of(s, seen | {key}) for s in parents[key]]
            starts = [s for s, _ in found if s]
            targets = [t for _, t in found if t]
            done[key] = (min(starts, default=None), max(targets, default=None))
        return done[key]

    return {key: resolve(key, frozenset()) for key in chosen}
