"""Score every open issue of some repos from GitHub and write the results back."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
import subprocess
import sys
from typing import Any

from llm_prompts.config.settings import configured
from llm_prompts.github import api
from llm_prompts.issues import fields, score
from llm_prompts.issues.org import nodes as org_nodes
from llm_prompts.issues.remote import parent_dates, writes
from llm_prompts.issues.remote.check import filing
from llm_prompts.issues.remote.values import (
    EFFORT_FIELD,
    PRIORITY_FIELD,
    START_FIELD,
    TARGET_FIELD,
    scored_author,
    stored,
)

NEEDS_FLAGS = "needs-flags"
PRIORITY_SCORE_FIELD = "Priority score"
EFFORT_SCORE_FIELD = "Effort score"
DAYS_TAKEN_FIELD = "Days taken"
EFFORT_HOURS = {"Low": 3, "Medium": 6, "High": 12}
DAY_HOURS = 24
STATUS_PROJECT = 1
STARTED_STATUS = "In Progress"
CLOSED_WITHIN_DAYS = 14
PAGE_SIZE = 25

_REPO_ISSUES = (
    """
query($o: String!, $r: String!, $after: String) {
  repository(owner: $o, name: $r) {
    labels(first: 100) { nodes { name } }
    issues(
      first: %d, states: [OPEN], after: $after,
      orderBy: {field: UPDATED_AT, direction: DESC}
    ) {
      pageInfo { hasNextPage endCursor }
      nodes {
        ...I
        number
        closedAt
        labels(first: 50) { nodes { name } }
        projectItems(first: 10) {
          nodes {
            project { number owner { ... on Organization { login } } }
            fieldValueByName(name: "Status") {
              ... on ProjectV2ItemFieldSingleSelectValue { name }
            }
          }
        }
      }
    }
  }
}
"""
    + fields.ISSUE_FIELDS_LIST
    + fields.VALUE_FRAGMENT
)
SUB_ISSUES = (
    """
query($id: ID!) {
  node(id: $id) { ... on Issue { SUB_ISSUES } }
}
""".replace("SUB_ISSUES", fields.SUB_ISSUES_SELECTION)
    + fields.VALUE_FRAGMENT
)
REPO_ISSUES = _REPO_ISSUES.replace("first: %d, states", f"first: {PAGE_SIZE}, states")
LIMIT_MESSAGE = writes.LIMIT_MESSAGE


def _read_page(
    owner: str, name: str, after: str | None, size: int
) -> tuple[dict[str, Any], int]:
    """Return a page and the page size that worked.

    Halves the size where GitHub limits the query.

    Raises:
        CalledProcessError: On any other GraphQL error, or at page size 1.
    """
    while True:
        query = _REPO_ISSUES.replace("first: %d, states", f"first: {size}, states")
        try:
            data = api.graphql(query, {"o": owner, "r": name, "after": after})
        except subprocess.CalledProcessError as error:
            if LIMIT_MESSAGE not in str(error.stderr) or size == 1:
                raise
            size //= 2
            continue
        return data["repository"], size


@dataclass(frozen=True)
class Item:
    """An issue with the facts its score reads."""

    repo: str
    node: dict[str, Any]
    facts: score.Facts
    result: score.Score
    points: int | None

    @property
    def number(self) -> int:
        """The issue number."""
        number: int = self.node["number"]
        return number

    @property
    def values(self) -> list[dict[str, Any]]:
        """The stored field values."""
        values: list[dict[str, Any]] = self.node["issueFieldValues"]["nodes"]
        return values

    @property
    def effort_hours(self) -> int:
        """The hours the issue takes, Medium where it has no Effort."""
        return EFFORT_HOURS[self.facts.effort or "Medium"]

    def status(self) -> str | None:
        """Return the Status of the issue in the org project."""
        owner = self.repo.partition("/")[0]
        for item in self.node["projectItems"]["nodes"]:
            project = item["project"]
            if project["number"] == STATUS_PROJECT and project["owner"] == {
                "login": owner
            }:
                return (item["fieldValueByName"] or {}).get("name")
        return None


def _item(repo: str, node: dict[str, Any]) -> Item:
    facts = fields.facts_of(node)
    points = None
    if facts.lines is not None or facts.effort_flags or facts.sub_efforts:
        try:
            points = score.effort_points(facts)
            facts = replace(facts, effort=score.effort(facts))
        except ValueError as error:
            sys.stderr.write(f"{repo}#{node['number']}: no Effort: {error}\n")
    return Item(repo, node, facts, score.score(facts), points)


def read_repo(repo: str) -> tuple[list[Item], set[str]]:
    """Return the open issues people filed in ``repo`` and its label names."""
    owner, _, name = repo.partition("/")
    items: list[Item] = []
    after = None
    size = PAGE_SIZE
    while True:
        data, size = _read_page(owner, name, after, size)
        page = data["issues"]
        for node in page["nodes"]:
            if not node["subIssues"].get("totalCount"):
                node["subIssues"] = {"nodes": []}
            else:
                node["subIssues"] = api.graphql(SUB_ISSUES, {"id": node["id"]})["node"][
                    "subIssues"
                ]
        items += [
            _item(repo, node) for node in page["nodes"] if scored_author(node["author"])
        ]
        if not page["pageInfo"]["hasNextPage"]:
            return items, {label["name"] for label in data["labels"]["nodes"]}
        after = page["pageInfo"]["endCursor"]


def rank(items: list[Item]) -> list[Item]:
    """Return the items best first."""
    return sorted(
        items,
        key=lambda i: (
            *score.rank_key(i.result.value, i.facts.effort, i.facts.age_days, i.number),
            i.repo,
        ),
    )


class Writer:
    """Collects the field values of an issue that differ from the stored ones."""

    def __init__(self, owner: str) -> None:
        nodes = org_nodes.issue_field_nodes(owner)
        self.owner = owner
        self.nodes = {node["name"]: node for node in nodes}
        self.logged: set[str] = set()

    def _field(self, name: str) -> dict[str, Any] | None:
        if name not in self.nodes and name not in self.logged:
            self.logged.add(name)
            sys.stderr.write(f"{self.owner} has no issue field `{name}`: skipped.\n")
        return self.nodes.get(name)

    def changes(
        self, item: Item, wanted: dict[str, float | str | None]
    ) -> list[dict[str, Any]]:
        """Return the input values for the ``wanted`` fields that differ."""
        values = []
        for name, new in wanted.items():
            field = self._field(name)
            old = stored(item.values, name)
            if field is None or new is None or new == old.get("value", old.get("name")):
                continue
            if "options" in field:
                ids = {option["name"]: option["id"] for option in field["options"]}
                if new not in ids:
                    sys.stderr.write(f"`{name}` has no option `{new}`: skipped.\n")
                    continue
                values.append(
                    {"fieldId": field["id"], "singleSelectOptionId": ids[new]}
                )
            elif name in {START_FIELD, TARGET_FIELD, DAYS_TAKEN_FIELD} and isinstance(
                new, str
            ):
                values.append({"fieldId": field["id"], "dateValue": new})
            else:
                values.append({"fieldId": field["id"], "numberValue": new})
        return values


def _started_lanes(
    ranked: list[Item], spans: set[tuple[str, int]], today: date
) -> list[int]:
    """Return the hours each lane still holds for In Progress issues."""
    lanes = [0] * int(configured("work.max_in_flight"))
    for item in ranked:
        if (item.repo, item.number) in spans or item.status() != STARTED_STATUS:
            continue
        start = stored(item.values, START_FIELD).get("value")
        begin = date.fromisoformat(start) if start else today
        left = item.effort_hours - (today - begin).days * DAY_HOURS
        lanes[lanes.index(min(lanes))] += max(0, left)
    return lanes


def _dates(ranked: list[Item], today: date) -> dict[tuple[str, int], dict[str, str]]:
    """Return the Start date and Target date to hold, by issue.

    A parent with open sub-issues takes no lane slot where they have dates: it
    spans them.
    """
    wanted: dict[tuple[str, int], dict[str, str]] = {}
    by_key = {(i.repo, i.number): i for i in ranked}
    parents = {
        key: parent_dates.open_subs(i.node)
        for key, i in by_key.items()
        if parent_dates.has_open_subs(i.node)
    }
    spans = parent_dates.derivable(
        parents, set(by_key) - set(parents), parent_dates.stored_dates
    )
    lanes = _started_lanes(ranked, spans, today)
    for item in ranked:
        if (item.repo, item.number) in spans:
            continue
        start = stored(item.values, START_FIELD).get("value")
        if not start and item.status() == STARTED_STATUS:
            start = today.isoformat()
            wanted[item.repo, item.number] = {START_FIELD: start}
        if start:
            begin, hours = date.fromisoformat(start), item.effort_hours
        else:
            lane = lanes.index(min(lanes))
            lanes[lane] += item.effort_hours
            begin, hours = today, lanes[lane]
        target = begin + timedelta(days=-(-hours // DAY_HOURS))
        wanted.setdefault((item.repo, item.number), {})[TARGET_FIELD] = (
            target.isoformat()
        )
    spanned = parent_dates.derive(
        parents,
        spans,
        lambda key: (
            wanted.get(key, {}).get(START_FIELD)
            or (
                stored(by_key[key].values, START_FIELD).get("value")
                if key in by_key
                else None
            ),
            wanted.get(key, {}).get(TARGET_FIELD),
        ),
        parent_dates.stored_dates,
    )
    for key, (first, end) in spanned.items():
        item = by_key[key]
        plan = wanted.setdefault(key, {})
        has_start = stored(item.values, START_FIELD).get("value")
        if not has_start and item.status() == STARTED_STATUS:
            plan[START_FIELD] = today.isoformat()
        elif not has_start and first:
            plan[START_FIELD] = first
        if end:
            plan[TARGET_FIELD] = end
    return wanted


def _days_taken(item: Item) -> dict[str, float | str | None]:
    start = stored(item.values, START_FIELD).get("value")
    closed = item.node["closedAt"]
    if not start or not closed:
        return {}
    taken = datetime.fromisoformat(closed).date()
    return {DAYS_TAKEN_FIELD: (taken - date.fromisoformat(start)).days}


def _add_label(item: Item, labels: set[str]) -> None:
    if item.facts.flags or NEEDS_FLAGS in {
        label["name"] for label in item.node["labels"]["nodes"]
    }:
        return
    if NEEDS_FLAGS not in labels:
        api.request("POST", f"/repos/{item.repo}/labels", {"name": NEEDS_FLAGS})
        labels.add(NEEDS_FLAGS)
    api.request(
        "POST",
        f"/repos/{item.repo}/issues/{item.number}/labels",
        {"labels": [NEEDS_FLAGS]},
    )


def run(
    repos: list[str],
    write: bool,
    dates: bool = False,
    number: int | None = None,
    today: date | None = None,
) -> list[str]:
    """Rank the open issues of ``repos`` and, with ``write``, store the results.

    ``number`` scores only that issue of the first repo. It reads that issue in
    full. With ``dates`` it also reads the stored scores of the other open issues,
    to plan the dates, and writes only the dates that change.

    Returns:
        One line per issue, best first.
    """
    from llm_prompts.issues.remote import single

    today = today or datetime.now(UTC).date()
    if number is not None:
        return single.run_one(repos, write, dates, number, today)
    read = {repo: read_repo(repo) for repo in repos}
    ranked = rank([item for items, _ in read.values() for item in items])
    wanted_dates = _dates(ranked, today) if dates else {}
    chosen = ranked
    if write:
        writers: dict[str, Writer] = {}
        pending: list[tuple[str, list[dict[str, Any]]]] = []
        for item in [*chosen, *(single.recently_closed(repos, today) if dates else [])]:
            owner = item.repo.partition("/")[0]
            writer = writers.setdefault(owner, Writer(owner))
            open_item = item.node["closedAt"] is None
            wanted: dict[str, float | str | None] = (
                {
                    PRIORITY_SCORE_FIELD: item.result.value,
                    EFFORT_SCORE_FIELD: item.points,
                    PRIORITY_FIELD: item.result.band,
                    EFFORT_FIELD: item.facts.effort,
                    **wanted_dates.get((item.repo, item.number), {}),
                }
                if open_item
                else _days_taken(item)
            )
            values = writer.changes(item, wanted)
            if values:
                pending.append((item.node["id"], values))
            if open_item:
                _add_label(item, read[item.repo][1])
                filing.flag(item, read[item.repo][1])
        writes.set_many(pending)
    return [
        f"{i.repo}#{i.number} score={i.result.value:.1f} band={i.result.band}"
        f" effort={i.facts.effort or '-'}"
        for i in chosen
    ]


@dataclass(frozen=True)
class Preview:
    """An open issue with its stored values and the item its inputs now score to."""

    item: Item
    priority: float | None
    band: str | None
    effort: str | None
    effort_points: int | None


def preview(repos: list[str]) -> list[Preview]:
    """Return the open issues of ``repos``, best first, with stored and new values.

    Reads only. Nothing is written to GitHub.
    """
    ranked = rank([i for repo in repos for i in read_repo(repo)[0]])
    rows = []
    for item in ranked:
        values = item.values
        rows.append(
            Preview(
                item,
                stored(values, PRIORITY_SCORE_FIELD).get("value"),
                stored(values, PRIORITY_FIELD).get("name"),
                stored(values, EFFORT_FIELD).get("name"),
                stored(values, EFFORT_SCORE_FIELD).get("value"),
            )
        )
    return rows


def _shown(old: object, new: object) -> str:
    def text(value: object) -> str:
        if value is None:
            return "-"
        return f"{value:.1f}" if isinstance(value, float) else str(value)

    return f"{text(old)}->{text(new)}"


def format_preview(rows: list[Preview]) -> list[str]:
    """Return one line per row: stored value, an arrow, the previewed value."""
    return [
        f"{row.item.repo}#{row.item.number}"
        f" priority={_shown(row.priority, row.item.result.value)}"
        f" band={_shown(row.band, row.item.result.band)}"
        f" effort={_shown(row.effort, row.item.facts.effort)}"
        f" effort_score={_shown(row.effort_points, row.item.points)}"
        for row in rows
    ]
