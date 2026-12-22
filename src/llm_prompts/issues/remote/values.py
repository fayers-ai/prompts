"""Read the values of the issue fields that the priority score uses."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from llm_prompts.issues import score

if TYPE_CHECKING:
    from collections.abc import Callable

FLAGS_FIELD = "Priority flags"
SEEN_FIELD = "Times seen"
PRIORITY_FIELD = "Priority"
LINES_FIELD = "Est lines"
EFFORT_FLAGS_FIELD = "Effort flags"
EFFORT_FIELD = "Effort"
DEADLINE_FIELD = "Deadline"
START_FIELD = "Start date"
TARGET_FIELD = "Target date"
# Bot logins whose issues still get a score. Every other bot is skipped.
SCORED_BOTS = frozenset({"fayers-ai-ci"})


def stored(nodes: list[dict[str, Any]], name: str) -> dict[str, Any]:
    """Return the stored value node of the field ``name``, or an empty dict."""
    return next((n for n in nodes if n.get("field", {}).get("name") == name), {})


def lines(node: dict[str, Any]) -> int | None:
    """Return the number of an Est lines value node, or None."""
    return None if node.get("value") is None else int(node["value"])


def expand_subs(
    subs: list[dict[str, Any]],
    fetch: Callable[[str], dict[str, Any]],
    seen: set[str] | None = None,
) -> None:
    """Set ``subIssues`` on each open sub-issue that has some, at every depth.

    ``fetch`` returns the ``subIssues`` value of an issue from its node id.
    An issue is fetched once, so a cycle ends.
    """
    seen = set() if seen is None else seen
    for sub in subs:
        node_id = sub.get("id")
        if sub["state"] != "OPEN" or not node_id or node_id in seen:
            continue
        seen.add(node_id)
        if (sub.get("subIssues") or {}).get("totalCount"):
            sub["subIssues"] = fetch(node_id)
            expand_subs(sub["subIssues"]["nodes"], fetch, seen)


def open_subs(node: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the open sub-issues loaded on ``node``."""
    subs = (node.get("subIssues") or {}).get("nodes", [])
    return [s for s in subs if s["state"] == "OPEN"]


def sub_efforts(subs: list[dict[str, Any]]) -> tuple[str, ...]:
    """Return the Effort of each open sub-issue at every depth that has one.

    A sub-issue counts through its open sub-issues, else by its own Effort.
    """
    found: list[str] = []
    for sub in subs:
        if sub["state"] != "OPEN":
            continue
        below = sub_efforts(open_subs(sub))
        name = stored(sub["issueFieldValues"]["nodes"], EFFORT_FIELD).get("name")
        if below:
            found += below
        elif name:
            found.append(str(name))
    return tuple(found)


def flags_of(node: dict[str, Any]) -> frozenset[str]:
    """Return the stored Priority flags of a related issue."""
    found = stored(node["issueFieldValues"]["nodes"], FLAGS_FIELD)
    return frozenset(o["name"] for o in found.get("options", []))


def base_of(node: dict[str, Any]) -> float:
    """Return the base score of a related issue from its stored flags."""
    return score.base(flags_of(node))


def age_days(created: str) -> float:
    """Return the days since the ISO timestamp ``created``."""
    return (datetime.now(UTC) - datetime.fromisoformat(created)).total_seconds() / 86400


def days_to_deadline(nodes: list[dict[str, Any]]) -> int | None:
    """Return the days from today to the Deadline value, or None when unset."""
    due = stored(nodes, DEADLINE_FIELD).get("value")
    if not due:
        return None
    return (date.fromisoformat(due) - datetime.now(UTC).date()).days


def child_value(node: dict[str, Any]) -> float:
    """Return the score of a sub-issue, from the base scores of the issues it links."""
    values = node["issueFieldValues"]["nodes"]
    children = open_subs(node)
    facts = score.Facts(
        flags=flags_of(node),
        times_seen=int(stored(values, SEEN_FIELD).get("value") or 1),
        age_days=age_days(node["createdAt"]),
        comments=node["comments"]["totalCount"],
        reactions=node["reactions"]["totalCount"],
        blocked_bases=tuple(
            base_of(n) for n in node["blocking"]["nodes"] if n["state"] == "OPEN"
        ),
        blocked_by_open=any(n["state"] == "OPEN" for n in node["blockedBy"]["nodes"]),
        days_to_deadline=days_to_deadline(values),
        effort=stored(values, EFFORT_FIELD).get("name"),
        child_values=tuple(child_value(n) for n in children),
        sub_efforts=sub_efforts(children),
    )
    return score.score(facts).value


def scored_author(author: dict[str, Any] | None) -> bool:
    """Return True where an issue by ``author`` gets a score.

    A bot gets one only where its login, without ``[bot]``, is in ``SCORED_BOTS``.
    """
    if author is None or author["__typename"] != "Bot":
        return True
    return author.get("login", "").removesuffix("[bot]") in SCORED_BOTS
