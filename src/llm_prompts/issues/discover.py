"""Find the user's open PRs in the own repos, for the pi work extension."""

from __future__ import annotations

import re
from typing import Any

from llm_prompts.github import api

_PATTERN = re.compile(
    r"^(?:https://|git@)?github\.com[/:](?P<owner>[\w.-]+)/(?P<name>[\w.*-]+?)(?:\.git)?$"
)
_QUERY = (
    "query($q: String!) { search(query: $q, type: ISSUE, first: 50) { nodes { "
    "... on PullRequest { number url title repository { nameWithOwner } "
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
        }
        for node in nodes
        if node and not node.get("mergeQueueEntry")
    ]
