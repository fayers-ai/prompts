"""Find the user's open PRs and open issues in own repos, for the pi work extension."""

from __future__ import annotations

import operator
import re
from typing import Any

from llm_prompts.github import api
from llm_prompts.issues.fields import (
    PRIORITY_SCORE_FIELD,
    VALUE_FRAGMENT,
    has_priority_fields,
)
from llm_prompts.issues.remote.values import stored

_PATTERN = re.compile(
    r"^(?:https://|git@)?github\.com[/:](?P<owner>[\w.-]+)/(?P<name>[\w.*-]+?)(?:\.git)?$"
)
_QUERY = (
    "query($q: String!) { search(query: $q, type: ISSUE, first: 50) { nodes { "
    "... on PullRequest { number url title updatedAt repository { nameWithOwner } "
    "mergeQueueEntry { id } } } } }"
)


def qualifiers(patterns: list[str]) -> list[str]:
    """Turn own-repo patterns into GitHub search qualifiers, skipping other hosts.

    Returns:
        The unique qualifiers, such as ``org:acme`` or ``repo:acme/widgets``.
    """
    found: list[str] = []
    for pattern in patterns:
        match = _PATTERN.match(pattern)
        if not match:
            continue
        owner, name = match["owner"], match["name"]
        found.append(f"org:{owner}" if name == "*" else f"repo:{owner}/{name}")
    return list(dict.fromkeys(found))


def own_prs(patterns: list[str]) -> list[dict[str, Any]]:
    """Return the user's open non-draft PRs in the own repos, none in a merge queue."""
    scope = qualifiers(patterns)
    if not scope:
        return []
    query = f"is:pr is:open draft:false author:{api.login()} {' '.join(scope)}"
    nodes = api.graphql(_QUERY, {"q": query})["search"]["nodes"]
    return [
        {
            "repo": node["repository"]["nameWithOwner"],
            "number": node["number"],
            "url": node["url"],
            "title": node["title"],
            "updatedAt": node["updatedAt"],
        }
        for node in nodes
        if node and not node.get("mergeQueueEntry")
    ]


_MAX_PAGES = 5
_ISSUE_QUERY = (
    "query($q: String!, $after: String) { search(query: $q, type: ISSUE, first: 100, "
    "after: $after) { pageInfo { hasNextPage endCursor } nodes { "
    "... on Issue { number url title createdAt updatedAt repository { nameWithOwner } "
    "closedByPullRequestsReferences(first: 1) { nodes { number } } %s } } } }"
)


def own_issues(patterns: list[str]) -> list[dict[str, Any]]:
    """Return open issues of the own repos, best Priority score first.

    Unscored issues follow, oldest first. An issue an open PR closes is dropped.
    """
    scope = qualifiers(patterns)
    if not scope:
        return []
    owners = {item.split(":", 1)[1].split("/")[0] for item in scope}
    scored = any(has_priority_fields(owner) for owner in owners)
    selection = "issueFieldValues(first: 20) { nodes { ...V } }" if scored else ""
    query = _ISSUE_QUERY % selection + (VALUE_FRAGMENT if scored else "")
    nodes: list[dict[str, Any]] = []
    after = None
    for _ in range(_MAX_PAGES):
        search = api.graphql(
            query, {"q": f"is:issue is:open {' '.join(scope)}", "after": after}
        )["search"]
        nodes += search["nodes"]
        if not search["pageInfo"]["hasNextPage"]:
            break
        after = search["pageInfo"]["endCursor"]
    found = [
        {
            "repo": node["repository"]["nameWithOwner"],
            "number": node["number"],
            "url": node["url"],
            "title": node["title"],
            "createdAt": node["createdAt"],
            "updatedAt": node["updatedAt"],
            "score": float(
                stored(
                    node.get("issueFieldValues", {}).get("nodes", []),
                    PRIORITY_SCORE_FIELD,
                ).get("value")
                or 0
            ),
        }
        for node in nodes
        if node and not node["closedByPullRequestsReferences"]["nodes"]
    ]
    found.sort(key=operator.itemgetter("createdAt"))
    found.sort(key=lambda issue: -issue["score"])
    return found
