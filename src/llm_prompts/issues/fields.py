"""Read and write the GitHub org issue fields that hold an issue's priority."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from llm_prompts.github import api
from llm_prompts.issues import score

FLAGS_FIELD = "Priority flags"
SEEN_FIELD = "Times seen"
PRIORITY_FIELD = "Priority"
BAND_NAMES = tuple(name for name, _ in score.BANDS)

ORG_FIELDS = """
query($o: String!) {
  organization(login: $o) {
    issueFields(first: 50) {
      nodes {
        __typename
        ... on IssueFieldMultiSelect { id name options { id name } }
        ... on IssueFieldNumber { id name }
        ... on IssueFieldSingleSelect { id name options { id name } }
      }
    }
  }
}
"""


ISSUE_STATE = """
query($o: String!, $r: String!, $n: Int!) {
  repository(owner: $o, name: $r) {
    issue(number: $n) {
      id
      author { __typename }
      authorAssociation
      issueDependenciesSummary { blocking }
      closedByPullRequestsReferences(first: 1, includeClosedPrs: false) { totalCount }
      issueFieldValues(first: 20) {
        nodes {
          __typename
          ... on IssueFieldMultiSelectValue { field { ... on IssueFieldCommon { name } } options { name } }
          ... on IssueFieldNumberValue { field { ... on IssueFieldCommon { name } } value }
          ... on IssueFieldSingleSelectValue { field { ... on IssueFieldCommon { name } } name }
        }
      }
    }
  }
}
"""
MEMBER_ASSOCIATIONS = ("OWNER", "MEMBER", "COLLABORATOR")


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
    flag_options: dict[str, str]
    seen_id: str
    priority_id: str
    band_options: dict[str, str]


def _find(
    nodes: list[dict[str, Any]], owner: str, name: str, kind: str, hint: str
) -> dict[str, Any]:
    for node in nodes:
        if node.get("name") == name and node["__typename"] == f"IssueField{kind}":
            return node
    raise FieldError(f"{owner} has no issue field `{name}` ({kind.lower()}). {hint}")


def _options(node: dict[str, Any], wanted: tuple[str, ...]) -> dict[str, str]:
    options = {option["name"]: option["id"] for option in node["options"]}
    missing = [name for name in wanted if name not in options]
    unknown = [name for name in options if name not in wanted]
    if missing or (unknown and node["name"] == FLAGS_FIELD):
        raise FieldError(
            f"Issue field `{node['name']}` lacks options {', '.join(missing) or 'none'}."
            f" It has unknown options {', '.join(unknown) or 'none'}."
            " score.py FLAG_NAMES and BANDS must match."
        )
    return {name: options[name] for name in wanted}


def org_fields(owner: str) -> OrgFields:
    """Return the org's score fields. Raise FieldError where one is missing or renamed."""
    data = api.graphql(ORG_FIELDS, {"o": owner})
    nodes = data["organization"]["issueFields"]["nodes"]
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
    return OrgFields(
        flags_id=flags["id"],
        flag_options=_options(flags, score.FLAG_NAMES),
        seen_id=seen["id"],
        priority_id=priority["id"],
        band_options=_options(priority, BAND_NAMES),
    )


@dataclass(frozen=True)
class IssueState:
    """An issue's node id, its stored band and the facts its score reads."""

    id: str
    band: str | None
    facts: score.Facts


def _stored(nodes: list[dict[str, Any]], name: str) -> dict[str, Any]:
    return next((n for n in nodes if n.get("field", {}).get("name") == name), {})


def issue_state(repo: str, number: int) -> IssueState:
    """Read an issue's stored fields and the live facts its score uses.

    Returns:
        The issue's node id, stored band and facts.
    """
    owner, _, name = repo.partition("/")
    data = api.graphql(ISSUE_STATE, {"o": owner, "r": name, "n": number})
    issue = data["repository"]["issue"]
    nodes = issue["issueFieldValues"]["nodes"]
    author = issue["author"]
    external = (
        author is not None
        and author["__typename"] != "Bot"
        and issue["authorAssociation"] not in MEMBER_ASSOCIATIONS
    )
    facts = score.Facts(
        flags=frozenset(
            o["name"] for o in _stored(nodes, FLAGS_FIELD).get("options", [])
        ),
        times_seen=int(_stored(nodes, SEEN_FIELD).get("value") or 1),
        blocking_open=issue["issueDependenciesSummary"]["blocking"],
        external=external,
        open_pr=bool(issue["closedByPullRequestsReferences"]["totalCount"]),
    )
    return IssueState(issue["id"], _stored(nodes, PRIORITY_FIELD).get("name"), facts)


def _values(
    org: OrgFields,
    facts: score.Facts,
    result: score.Score,
    before: IssueState | None,
    write_seen: bool,
) -> list[dict[str, Any]]:
    """Return the field values that differ from ``before``, in the shape of IssueFieldCreateOrUpdateInput."""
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
    if result.band != (before.band if before else None):
        values.append(
            {
                "fieldId": org.priority_id,
                "singleSelectOptionId": org.band_options[result.band],
            }
        )
    return values


def rescore(
    repo: str,
    number: int,
    flags: frozenset[str] | None = None,
    times_seen: int | None = None,
) -> score.Score:
    """Score an issue from its live facts and write what changed in one call.

    ``flags`` replaces the stored flags. ``times_seen`` only raises Times seen.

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
    result = score.score(facts)
    values = _values(
        org, facts, result, state, facts.times_seen != state.facts.times_seen
    )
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


def create_issue(repo: str, issue: NewIssue) -> tuple[str, score.Score]:
    """Create an issue holding its flags and band.

    Returns:
        The URL of the new issue and its score.
    """
    owner, _, name = repo.partition("/")
    org = org_fields(owner)
    facts = score.Facts(flags=issue.flags, times_seen=issue.times_seen or 1)
    result = score.score(facts)
    repository = api.graphql(REPO_IDS, {"o": owner, "r": name})["repository"]
    payload: dict[str, Any] = {
        "repositoryId": repository["id"],
        "title": issue.title,
        "body": issue.body,
        "labelIds": _named_ids(repository["labels"]["nodes"], issue.labels, "label"),
        "issueFields": _values(org, facts, result, None, issue.times_seen is not None),
    }
    if issue.type_name:
        payload["issueTypeId"] = _named_ids(
            repository["issueTypes"]["nodes"], [issue.type_name], "issue type"
        )[0]
    created = api.graphql(CREATE_ISSUE, {"input": payload})["createIssue"]["issue"]
    return created["url"], result
