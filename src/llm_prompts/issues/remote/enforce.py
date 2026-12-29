"""The file-issue process that ``issue create`` runs itself.

The duplicate search is a GitHub API call and always runs.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from urllib.parse import quote

from llm_prompts.github import api

_STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "with",
        "add",
        "fix",
        "make",
        "use",
        "when",
        "not",
        "no",
    ]
)
_STATUSES = """
query($o: String!, $r: String!) {
  repository(owner: $o, name: $r) { planningStatuses(first: 20) { nodes { id name } } }
}
"""
_SET_STATUS = """
mutation($i: ID!, $s: ID!) {
  setIssueStatus(input: {issueId: $i, statusId: $s}) { issue { status { name } } }
}
"""
_NODE_ID = """
query($o: String!, $r: String!, $n: Int!) {
  repository(owner: $o, name: $r) { issue(number: $n) {
    id databaseId status { name }
  } }
}
"""


class TaggerError(Exception):
    """A tagger did not give a usable answer."""


@dataclass(frozen=True)
class Tags:
    """The tagger output: priority flags, est lines and effort flags."""

    flags: frozenset[str]
    lines: int | None
    effort_flags: frozenset[str]


def keywords(title: str) -> list[str]:
    """Return the distinctive words of ``title``.

    Returns:
        At most six words.
    """
    words = re.findall(r"[A-Za-z][\w-]{2,}", title.lower())
    return list(dict.fromkeys(w for w in words if w not in _STOP_WORDS))[:6]


def duplicates(repo: str, title: str) -> list[str]:
    """Return open and closed issues and PRs of ``repo`` that share title words.

    Returns:
        One ``#n title (state)`` line per match, or an empty list.
    """
    words = keywords(title)
    if not words:
        return []
    query = quote(f"repo:{repo} {' '.join(words)}")
    found = api.request("GET", f"/search/issues?q={query}&per_page=10")
    needed = min(2, len(words))
    hits = []
    for item in found.get("items", []):
        text = str(item["title"]).lower()
        if sum(word in text for word in words) >= needed:
            kind = "PR" if "pull_request" in item else "issue"
            hits.append(f"#{item['number']} {item['title']} ({kind}, {item['state']})")
    return hits


def finish(repo: str, number: int, parent: int | None) -> str | None:
    """Link a new issue to its parent and set a Status where none is set.

    Returns:
        The Status set, or None where a project workflow had set one.

    Raises:
        TaggerError: No Status is set and the repo has neither Backlog nor Todo.
    """
    owner, _, name = repo.partition("/")
    issue = api.graphql(_NODE_ID, {"o": owner, "r": name, "n": number})["repository"][
        "issue"
    ]
    status = None
    if not issue.get("status"):
        nodes = api.graphql(_STATUSES, {"o": owner, "r": name})["repository"][
            "planningStatuses"
        ]["nodes"]
        by_name = {node["name"]: node["id"] for node in nodes}
        status = next((s for s in ("Backlog", "Todo") if s in by_name), None)
        if status is None:
            raise TaggerError(f"{repo} has no Backlog or Todo status.")
        api.graphql(_SET_STATUS, {"i": issue["id"], "s": by_name[status]})
    if parent is not None:
        api.request(
            "POST",
            f"/repos/{repo}/issues/{parent}/sub_issues",
            {"sub_issue_id": issue["databaseId"]},
        )
    return status
