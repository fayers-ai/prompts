"""Score one issue and plan the dates without reading every open issue.

It also holds the shared closed-issue reader.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from llm_prompts.github import api
from llm_prompts.issues import fields, score
from llm_prompts.issues.remote import writes
from llm_prompts.issues.remote.batch import (
    CLOSED_WITHIN_DAYS,
    EFFORT_SCORE_FIELD,
    PRIORITY_SCORE_FIELD,
    Item,
    Writer,
    _add_label,
    _dates,
    _days_taken,
    _item,
    rank,
)
from llm_prompts.issues.remote.values import (
    EFFORT_FIELD,
    PRIORITY_FIELD,
    age_days,
    scored_author,
    stored,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import date

MAX_READERS = 8

_PROJECT_ITEM = """
            project { number owner { ... on Organization { login } } }
            fieldValueByName(name: "Status") {
              ... on ProjectV2ItemFieldSingleSelectValue { name }
            }
"""

ONE_ISSUE = (
    """
query($o: String!, $r: String!, $n: Int!) {
  repository(owner: $o, name: $r) {
    labels(first: 100) { nodes { name } }
    issue(number: $n) {
      ...I
      number
      closedAt
      labels(first: 50) { nodes { name } }
      projectItems(first: 10) { nodes { PROJECT_ITEM } }
    }
  }
}
""".replace("PROJECT_ITEM", _PROJECT_ITEM)
    + fields.ISSUE_FIELDS
    + fields.VALUE_FRAGMENT
)
_LIGHT_SUB = """
          state number repository { nameWithOwner }
          issueFieldValues(first: 20) { nodes { ...V } }
"""
LIGHT_ISSUES = (
    """
query($o: String!, $r: String!, $after: String) {
  repository(owner: $o, name: $r) {
    issues(
      first: 100, states: [OPEN], after: $after,
      orderBy: {field: UPDATED_AT, direction: DESC}
    ) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id
        number
        closedAt
        createdAt
        author { __typename login }
        subIssues(first: 100) { nodes { SUBS } }
        issueFieldValues(first: 20) { nodes { ...V } }
        projectItems(first: 10) { nodes { PROJECT_ITEM } }
      }
    }
  }
}
""".replace("PROJECT_ITEM", _PROJECT_ITEM).replace("SUBS", _LIGHT_SUB)
    + fields.VALUE_FRAGMENT
)

CLOSED_ISSUES = (
    """
query($o: String!, $r: String!, $since: DateTime!, $after: String) {
  repository(owner: $o, name: $r) {
    issues(
      first: 100, states: [CLOSED], after: $after,
      filterBy: {since: $since}
    ) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id
        number
        closedAt
        createdAt
        author { __typename login }
        issueFieldValues(first: 20) { nodes { ...V } }
      }
    }
  }
}
"""
    + fields.VALUE_FRAGMENT
)


def read_one(repo: str, number: int) -> tuple[Item | None, set[str]]:
    """Return one issue of ``repo`` (open or closed) and the repo's label names.

    The issue is None where a bot opened it.
    """
    owner, _, name = repo.partition("/")
    data = api.graphql(ONE_ISSUE, {"o": owner, "r": name, "n": number})["repository"]
    node = data["issue"]
    labels = {label["name"] for label in data["labels"]["nodes"]}
    if not scored_author(node["author"]):
        return None, labels
    fields.expand_sub_issues(node["subIssues"]["nodes"])
    return _item(repo, node), labels


def _stored_item(repo: str, node: dict[str, Any]) -> Item:
    """Return an item that holds the stored score and Effort, not a computed one."""
    values = node["issueFieldValues"]["nodes"]
    value = float(stored(values, PRIORITY_SCORE_FIELD).get("value") or 0)
    facts = score.Facts(
        flags=frozenset(),
        age_days=age_days(node["createdAt"]),
        effort=stored(values, EFFORT_FIELD).get("name"),
    )
    return Item(repo, node, facts, score.Score(value, value, score.band(value)), None)


def read_stored(repo: str) -> list[Item]:
    """Return the open issues people filed in ``repo``, with their stored scores.

    Reads no sub-issues and no related issues, so it is much cheaper than
    ``read_repo``.
    """
    owner, _, name = repo.partition("/")
    items: list[Item] = []
    after = None
    while True:
        page = api.graphql(LIGHT_ISSUES, {"o": owner, "r": name, "after": after})[
            "repository"
        ]["issues"]
        items += [
            _stored_item(repo, node)
            for node in page["nodes"]
            if scored_author(node["author"])
        ]
        if not page["pageInfo"]["hasNextPage"]:
            return items
        after = page["pageInfo"]["endCursor"]


def _read_in_parallel(
    read: Callable[[str], list[Item]], repos: list[str]
) -> list[Item]:
    """Return the items ``read`` finds in each of ``repos``, reading in parallel."""
    with ThreadPoolExecutor(max_workers=min(MAX_READERS, len(repos) or 1)) as pool:
        return [item for items in pool.map(read, repos) for item in items]


def read_stored_many(repos: list[str]) -> list[Item]:
    """Return the stored-score issues of ``repos``, reading them in parallel."""
    return _read_in_parallel(read_stored, repos)


def read_closed(repo: str, cutoff: date) -> list[Item]:
    """Return the issues of ``repo`` closed on or after ``cutoff``.

    Reads only the fields the date plan uses.
    """
    owner, _, name = repo.partition("/")
    since = f"{cutoff.isoformat()}T00:00:00Z"
    items: list[Item] = []
    after = None
    while True:
        page = api.graphql(
            CLOSED_ISSUES, {"o": owner, "r": name, "since": since, "after": after}
        )["repository"]["issues"]
        items += [
            _stored_item(repo, node)
            for node in page["nodes"]
            if scored_author(node["author"])
            and node["closedAt"]
            and datetime.fromisoformat(node["closedAt"]).date() >= cutoff
        ]
        if not page["pageInfo"]["hasNextPage"]:
            return items
        after = page["pageInfo"]["endCursor"]


def recently_closed(repos: list[str], today: date) -> list[Item]:
    """Return the issues of ``repos`` closed lately, reading the repos in parallel."""
    cutoff = today - timedelta(days=CLOSED_WITHIN_DAYS)
    return _read_in_parallel(lambda repo: read_closed(repo, cutoff), repos)


def _line(item: Item) -> str:
    return (
        f"{item.repo}#{item.number} score={item.result.value:.1f}"
        f" band={item.result.band} effort={item.facts.effort or '-'}"
    )


def run_one(
    repos: list[str], write: bool, dates: bool, number: int, today: date
) -> list[str]:
    """Score issue ``number`` of the first repo and, with ``write``, store it.

    With ``dates``, plan the dates from the stored scores of the open issues of
    ``repos`` and write only the dates that change.

    Returns:
        The result line of the issue, or none where it is closed or a bot's.
    """
    repo = repos[0]
    one, labels = read_one(repo, number)
    if one is None:
        return []
    closed = one.node["closedAt"] is not None
    wanted_by_issue: dict[tuple[str, int], dict[str, float | str | None]] = {}
    others: dict[tuple[str, int], Item] = {}
    if closed:
        wanted_by_issue[repo, number] = _days_taken(one) if dates else {}
    else:
        wanted_by_issue[repo, number] = {
            PRIORITY_SCORE_FIELD: one.result.value,
            EFFORT_SCORE_FIELD: one.points,
            PRIORITY_FIELD: one.result.band,
            EFFORT_FIELD: one.facts.effort,
        }
        if dates:
            ranked = rank(
                [
                    one,
                    *(
                        i
                        for i in read_stored_many(repos)
                        if (i.repo, i.number) != (repo, number)
                    ),
                ]
            )
            others = {(i.repo, i.number): i for i in ranked}
            for key, planned in _dates(ranked, today).items():
                wanted_by_issue.setdefault(key, {}).update(planned)
    if write:
        writers: dict[str, Writer] = {}
        pending: list[tuple[str, list[dict[str, Any]]]] = []
        for key, wanted in wanted_by_issue.items():
            item = one if key == (repo, number) else others[key]
            owner = item.repo.partition("/")[0]
            writer = writers.setdefault(owner, Writer(owner))
            if values := writer.changes(item, wanted):
                pending.append((item.node["id"], values))
        if not closed:
            _add_label(one, labels)
        writes.set_many(pending)
    return [] if closed else [_line(one)]
