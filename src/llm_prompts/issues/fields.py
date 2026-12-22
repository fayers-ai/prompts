"""Read and write the GitHub org issue fields that hold an issue's priority and effort."""

from __future__ import annotations

from collections import UserDict
from dataclasses import dataclass, replace
import sys
from typing import Any

from llm_prompts.github import api
from llm_prompts.issues import score
from llm_prompts.issues.org.nodes import issue_field_nodes
from llm_prompts.issues.remote.values import (
    EFFORT_FIELD,
    EFFORT_FLAGS_FIELD,
    FLAGS_FIELD,
    LINES_FIELD,
    PRIORITY_FIELD,
    SEEN_FIELD,
    age_days,
    base_of,
    child_value,
    days_to_deadline,
    expand_subs,
    lines,
    open_subs,
    scored_author,
    stored,
    sub_efforts,
)

BAND_NAMES = tuple(name for name, _ in score.BANDS)
EFFORT_NAMES = tuple(name for name, _ in score.EFFORT_BANDS)

VALUE_FRAGMENT = """
fragment V on IssueFieldValue {
  __typename
  ... on IssueFieldMultiSelectValue { field { ... on IssueFieldCommon { name } } options { name } }
  ... on IssueFieldNumberValue { field { ... on IssueFieldCommon { name } } value }
  ... on IssueFieldDateValue { field { ... on IssueFieldCommon { name } } value }
  ... on IssueFieldSingleSelectValue { field { ... on IssueFieldCommon { name } } name }
}
"""

SUB_ISSUES_SELECTION = """subIssues(first: 100) {
    nodes {
      id
      state
      number
      subIssues(first: 1) { totalCount }
      repository { nameWithOwner }
      createdAt
      comments { totalCount }
      reactions { totalCount }
      blockedBy(first: 50) { nodes { state } }
      blocking(first: 50) { nodes { state issueFieldValues(first: 20) { nodes { ...V } } } }
      issueFieldValues(first: 20) { nodes { ...V } }
    }
  }
"""
_ISSUE_FIELDS = """
fragment I on Issue {
  id
  body
  author { __typename login }
  createdAt
  comments { totalCount }
  reactions { totalCount }
  issueFieldValues(first: 20) { nodes { ...V } }
  blockedBy(first: 50) { nodes { state } }
  blocking(first: 50) { nodes { state issueFieldValues(first: 20) { nodes { ...V } } } }
  parent { state issueFieldValues(first: 20) { nodes { ...V } } }
  SUB_ISSUES
}
"""
ISSUE_FIELDS = _ISSUE_FIELDS.replace("SUB_ISSUES", SUB_ISSUES_SELECTION)
# The issue list reads the sub-issues of an issue only where it has some.
ISSUE_FIELDS_LIST = _ISSUE_FIELDS.replace(
    "SUB_ISSUES", "subIssues(first: 1) { totalCount }"
)
SUB_ISSUES_QUERY = (
    """
query($id: ID!) {
  node(id: $id) { ... on Issue { SUB_ISSUES } }
}
""".replace("SUB_ISSUES", SUB_ISSUES_SELECTION)
    + VALUE_FRAGMENT
)


def expand_sub_issues(subs: list[dict[str, Any]]) -> None:
    """Load the sub-issues of the open sub-issues in ``subs``, at every depth."""
    expand_subs(
        subs,
        lambda i: api.graphql(SUB_ISSUES_QUERY, {"id": i})["node"]["subIssues"],
    )


ISSUE_STATE = (
    """
query($o: String!, $r: String!, $n: Int!) {
  repository(owner: $o, name: $r) {
    issue(number: $n) { ...I }
  }
}
"""
    + ISSUE_FIELDS
    + VALUE_FRAGMENT
)


SET_FIELDS = """
mutation($i: ID!, $v: [IssueFieldCreateOrUpdateInput!]!) {
  setIssueFieldValue(input: {issueId: $i, issueFields: $v}) { clientMutationId }
}
"""
REPO_IDS = """
query($o: String!, $r: String!) {
  repository(owner: $o, name: $r) {
    id
    issueTypes(first: 20) { nodes { id name } }
    labels(first: 100) { nodes { id name } }
  }
}
"""
CREATE_ISSUE = """
mutation($input: CreateIssueInput!) {
  createIssue(input: $input) { issue { number url } }
}
"""


class FieldError(Exception):
    """An org issue field is missing or does not match the score."""


@dataclass(frozen=True)
class OrgFields:
    """The ids of the org fields the score reads and writes."""

    flags_id: str
    flag_options: Options
    seen_id: str
    priority_id: str
    band_options: Options
    lines_id: str
    effort_flags_id: str
    effort_flag_options: Options
    effort_id: str
    effort_options: Options


def _find(
    nodes: list[dict[str, Any]], owner: str, name: str, kind: str, hint: str
) -> dict[str, Any]:
    for node in nodes:
        if node.get("name") == name and node["__typename"] == f"IssueField{kind}":
            return node
    raise FieldError(f"{owner} has no issue field `{name}` ({kind.lower()}). {hint}")


class Options(UserDict[str, str]):
    """The option ids of a select field. A name the field lacks raises FieldError."""

    def __init__(self, field: str, ids: dict[str, str]) -> None:
        super().__init__(ids)
        self.field = field

    def __missing__(self, name: str) -> str:
        raise FieldError(
            f"Issue field `{self.field}` has no option `{name}`. Add it to the org field."
        )


def _options(node: dict[str, Any], wanted: tuple[str, ...]) -> Options:
    options = {option["name"]: option["id"] for option in node["options"]}
    for name in sorted(set(options) - set(wanted)):
        sys.stderr.write(f"Ignoring option `{name}` of `{node['name']}`.\n")
    return Options(node["name"], {n: options[n] for n in wanted if n in options})


def has_priority_fields(owner: str) -> bool:
    """Report whether the org has the Priority issue field.

    Returns:
        True where the org has it.
    """
    nodes = issue_field_nodes(owner)
    return any(node.get("name") == PRIORITY_FIELD for node in nodes)


def org_fields(owner: str) -> OrgFields:
    """Return the org's score fields. Raise FieldError where one is missing or renamed."""
    nodes = issue_field_nodes(owner)
    flags = _find(
        nodes,
        owner,
        FLAGS_FIELD,
        "MultiSelect",
        f"Create it with options: {', '.join(score.FLAG_NAMES)}.",
    )
    seen = _find(nodes, owner, SEEN_FIELD, "Number", "Create it.")
    priority = _find(
        nodes,
        owner,
        PRIORITY_FIELD,
        "SingleSelect",
        f"Create it with options: {', '.join(BAND_NAMES)}.",
    )
    lines = _find(nodes, owner, LINES_FIELD, "Number", "Create it.")
    effort_flags = _find(
        nodes,
        owner,
        EFFORT_FLAGS_FIELD,
        "MultiSelect",
        f"Create it with options: {', '.join(score.EFFORT_FLAG_NAMES)}.",
    )
    effort = _find(
        nodes,
        owner,
        EFFORT_FIELD,
        "SingleSelect",
        f"Create it with options: {', '.join(EFFORT_NAMES)}.",
    )
    return OrgFields(
        flags_id=flags["id"],
        flag_options=_options(flags, score.FLAG_NAMES),
        seen_id=seen["id"],
        priority_id=priority["id"],
        band_options=_options(priority, BAND_NAMES),
        lines_id=lines["id"],
        effort_flags_id=effort_flags["id"],
        effort_flag_options=_options(effort_flags, score.EFFORT_FLAG_NAMES),
        effort_id=effort["id"],
        effort_options=_options(effort, EFFORT_NAMES),
    )


@dataclass(frozen=True)
class IssueState:
    """An issue's node id, its stored band and the facts its score reads."""

    id: str
    band: str | None
    effort: str | None
    facts: score.Facts


def facts_of(issue: dict[str, Any]) -> score.Facts:
    """Return the facts the score reads from an ``ISSUE_FIELDS`` issue node."""
    nodes = issue["issueFieldValues"]["nodes"]
    efforts = sub_efforts(issue["subIssues"]["nodes"])
    opens = open_subs(issue)
    parent = issue["parent"]
    return score.Facts(
        flags=frozenset(
            o["name"] for o in stored(nodes, FLAGS_FIELD).get("options", [])
        ),
        times_seen=int(stored(nodes, SEEN_FIELD).get("value") or 1),
        age_days=age_days(issue["createdAt"]),
        comments=issue["comments"]["totalCount"],
        reactions=issue["reactions"]["totalCount"],
        blocked_bases=tuple(
            base_of(n) for n in issue["blocking"]["nodes"] if n["state"] == "OPEN"
        ),
        blocked_by_open=any(n["state"] == "OPEN" for n in issue["blockedBy"]["nodes"]),
        related_bases=tuple(
            base_of(n)
            for n in ([parent] if parent and parent["state"] == "OPEN" else []) + opens
        ),
        child_values=tuple(child_value(n) for n in opens),
        days_to_deadline=days_to_deadline(nodes),
        effort=stored(nodes, EFFORT_FIELD).get("name"),
        lines=lines(stored(nodes, LINES_FIELD)),
        effort_flags=frozenset(
            o["name"] for o in stored(nodes, EFFORT_FLAGS_FIELD).get("options", [])
        ),
        sub_efforts=efforts,
    )


def issue_state(repo: str, number: int) -> IssueState:
    """Read an issue's stored fields and the live facts its score uses.

    Returns:
        The issue's node id, stored band and facts.

    Raises:
        ValueError: When a bot opened the issue.
    """
    owner, _, name = repo.partition("/")
    data = api.graphql(ISSUE_STATE, {"o": owner, "r": name, "n": number})
    issue = data["repository"]["issue"]
    nodes = issue["issueFieldValues"]["nodes"]
    if not scored_author(issue["author"]):
        raise ValueError(f"#{number} was opened by a bot and gets no score.")
    expand_sub_issues(issue["subIssues"]["nodes"])
    facts = facts_of(issue)
    return IssueState(
        issue["id"],
        stored(nodes, PRIORITY_FIELD).get("name"),
        stored(nodes, EFFORT_FIELD).get("name"),
        facts,
    )


PRIORITY_SCORE_FIELD = "Priority score"
STORED_SCORE = (
    """
query($o: String!, $r: String!, $n: Int!) {
  repository(owner: $o, name: $r) {
    issue(number: $n) { issueFieldValues(first: 20) { nodes { ...V } } }
  }
}
"""
    + VALUE_FRAGMENT
)


def stored_priority_score(repo: str, number: int) -> float | None:
    """Return the stored Priority score of an issue, or None when it has none."""
    owner, _, name = repo.partition("/")
    data = api.graphql(STORED_SCORE, {"o": owner, "r": name, "n": number})
    nodes = data["repository"]["issue"]["issueFieldValues"]["nodes"]
    value = stored(nodes, PRIORITY_SCORE_FIELD).get("value")
    return None if value is None else float(value)


def _values(
    org: OrgFields,
    facts: score.Facts,
    result: score.Score,
    before: IssueState | None,
    write_seen: bool,
) -> list[dict[str, Any]]:
    """Return the field values that differ from ``before``, in the shape of IssueFieldCreateOrUpdateInput."""
    values = _input_values(org, facts, before, write_seen)
    if result.band != (before.band if before else None):
        values.append(
            {
                "fieldId": org.priority_id,
                "singleSelectOptionId": org.band_options[result.band],
            }
        )
    return values


def _input_values(
    org: OrgFields, facts: score.Facts, before: IssueState | None, write_seen: bool
) -> list[dict[str, Any]]:
    """Return the Priority input values (flags, Times seen) that differ from ``before``."""
    values: list[dict[str, Any]] = []
    if facts.flags != (before.facts.flags if before else frozenset()):
        ids = [org.flag_options[n] for n in score.FLAG_NAMES if n in facts.flags]
        values.append(
            {"fieldId": org.flags_id, "multiSelectOptionIds": ids}
            if ids
            else {"fieldId": org.flags_id, "delete": True}
        )
    if write_seen:
        values.append({"fieldId": org.seen_id, "numberValue": facts.times_seen})
    return values


def _effort_values(
    org: OrgFields, facts: score.Facts, before: IssueState | None, band: str | None
) -> list[dict[str, Any]]:
    """Return the Effort field values that differ from ``before``."""
    values: list[dict[str, Any]] = []
    before_facts = before.facts if before else None
    if facts.lines != (before_facts.lines if before_facts else None):
        values.append(
            {"fieldId": org.lines_id, "numberValue": facts.lines}
            if facts.lines is not None
            else {"fieldId": org.lines_id, "delete": True}
        )
    if facts.effort_flags != (
        before_facts.effort_flags if before_facts else frozenset()
    ):
        ids = [
            org.effort_flag_options[n]
            for n in score.EFFORT_FLAG_NAMES
            if n in facts.effort_flags
        ]
        values.append(
            {"fieldId": org.effort_flags_id, "multiSelectOptionIds": ids}
            if ids
            else {"fieldId": org.effort_flags_id, "delete": True}
        )
    if band is not None and band != (before.effort if before else None):
        values.append(
            {
                "fieldId": org.effort_id,
                "singleSelectOptionId": org.effort_options[band],
            }
        )
    return values


@dataclass(frozen=True)
class EffortInputs:
    """The Effort inputs a caller passes. None keeps the stored value."""

    lines: int | None = None
    flags: frozenset[str] | None = None


def rescore(
    repo: str,
    number: int,
    flags: frozenset[str] | None = None,
    times_seen: int | None = None,
    effort: EffortInputs | None = None,
) -> score.Score:
    """Score an issue from its live facts and write what changed in one call.

    ``flags`` replaces the stored flags. ``times_seen`` only raises Times seen.
    ``effort`` replaces the stored Effort inputs.
    An issue with no Effort inputs at all keeps its Effort.

    Returns:
        The score of the issue.
    """
    org = org_fields(repo.partition("/")[0])
    state = issue_state(repo, number)
    facts = state.facts
    if flags is not None:
        facts = replace(facts, flags=frozenset(flags))
    if times_seen is not None:
        facts = replace(facts, times_seen=max(times_seen, facts.times_seen))
    given = effort or EffortInputs()
    if given.lines is not None:
        facts = replace(facts, lines=given.lines)
    if given.flags is not None:
        facts = replace(facts, effort_flags=given.flags)
    has_inputs = facts.lines is not None or facts.effort_flags or facts.sub_efforts
    band = score.effort(facts) if has_inputs or given != EffortInputs() else None
    facts = replace(facts, effort=band or facts.effort)
    result = score.score(facts)
    values = _values(
        org, facts, result, state, facts.times_seen != state.facts.times_seen
    ) + _effort_values(org, facts, state, band)
    if values:
        api.graphql(SET_FIELDS, {"i": state.id, "v": values})
    return result


def _named_ids(nodes: list[dict[str, str]], names: list[str], kind: str) -> list[str]:
    ids = {node["name"]: node["id"] for node in nodes}
    unknown = [name for name in names if name not in ids]
    if unknown:
        raise FieldError(f"The repo has no {kind} {', '.join(unknown)}.")
    return [ids[name] for name in names]


@dataclass(frozen=True)
class NewIssue:
    """What ``create_issue`` files."""

    title: str
    body: str
    type_name: str | None
    labels: list[str]
    flags: frozenset[str]
    times_seen: int | None
    lines: int | None = None
    effort_flags: frozenset[str] = frozenset()


def create_issue(repo: str, issue: NewIssue) -> str:
    """Create an issue holding its scoring inputs.

    Writes the flags, Times seen, Est lines and effort flags only. The
    scoring workflow sets Priority and Effort.

    Returns:
        The URL of the new issue.
    """
    owner, _, name = repo.partition("/")
    org = org_fields(owner)
    facts = score.Facts(
        flags=issue.flags,
        times_seen=issue.times_seen or 1,
        lines=issue.lines,
        effort_flags=issue.effort_flags,
    )
    repository = api.graphql(REPO_IDS, {"o": owner, "r": name})["repository"]
    payload: dict[str, Any] = {
        "repositoryId": repository["id"],
        "title": issue.title,
        "body": issue.body,
        "labelIds": _named_ids(repository["labels"]["nodes"], issue.labels, "label"),
        "issueFields": _input_values(org, facts, None, issue.times_seen is not None)
        + _effort_values(org, facts, None, None),
    }
    if issue.type_name:
        payload["issueTypeId"] = _named_ids(
            repository["issueTypes"]["nodes"], [issue.type_name], "issue type"
        )[0]
    created = api.graphql(CREATE_ISSUE, {"input": payload})["createIssue"]["issue"]
    return str(created["url"])
