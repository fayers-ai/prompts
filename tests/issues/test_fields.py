"""Tests for the GitHub issue fields of the priority score."""

from __future__ import annotations

from typing import Any

import pytest

from llm_prompts.github import api
from llm_prompts.issues import fields
from llm_prompts.issues.score import EFFORT_FLAG_NAMES, FLAG_NAMES, Facts


def _options(*names: str) -> list[dict[str, str]]:
    return [{"id": f"opt-{name}", "name": name} for name in names]


def _org_nodes(
    flags: tuple[str, ...] = FLAG_NAMES,
    bands: tuple[str, ...] = ("Urgent", "High", "Medium", "Low"),
    skip: str = "",
) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = [
        {
            "__typename": "IssueFieldMultiSelect",
            "id": "f-flags",
            "name": "Priority flags",
            "options": _options(*flags),
        },
        {"__typename": "IssueFieldNumber", "id": "f-seen", "name": "Times seen"},
        {
            "__typename": "IssueFieldSingleSelect",
            "id": "f-priority",
            "name": "Priority",
            "options": _options(*bands),
        },
        {"__typename": "IssueFieldNumber", "id": "f-lines", "name": "Est lines"},
        {
            "__typename": "IssueFieldMultiSelect",
            "id": "f-eflags",
            "name": "Effort flags",
            "options": _options(*EFFORT_FLAG_NAMES),
        },
        {
            "__typename": "IssueFieldSingleSelect",
            "id": "f-effort",
            "name": "Effort",
            "options": _options("High", "Medium", "Low"),
        },
        {"__typename": "IssueFieldDate", "name": "Start date"},
    ]
    return [node for node in nodes if node["name"] != skip]


def _serve(monkeypatch: pytest.MonkeyPatch, nodes: list[dict[str, Any]]) -> None:
    def graphql(query: str, variables: dict[str, Any]) -> object:
        assert "issueFields" in query
        return {"organization": {"issueFields": {"nodes": nodes}}}

    monkeypatch.setattr(api, "graphql", graphql)


def test_org_fields_reads_field_and_option_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _org_nodes())
    found = fields.org_fields("acme")
    assert (found.flags_id, found.seen_id, found.priority_id) == (
        "f-flags",
        "f-seen",
        "f-priority",
    )
    assert found.flag_options["Harm"] == "opt-Harm"
    assert found.band_options["Urgent"] == "opt-Urgent"


@pytest.mark.parametrize(
    "missing",
    ["Priority flags", "Times seen", "Priority", "Est lines", "Effort flags", "Effort"],
)
def test_missing_field_fails_naming_it(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    _serve(monkeypatch, _org_nodes(skip=missing))
    with pytest.raises(fields.FieldError, match=f"acme has no issue field `{missing}`"):
        fields.org_fields("acme")


def test_renamed_option_fails_naming_missing_and_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    renamed = tuple(
        "Stops work" if name == "Stops sessions" else name for name in FLAG_NAMES
    )
    _serve(monkeypatch, _org_nodes(flags=renamed))
    with pytest.raises(fields.FieldError) as raised:
        fields.org_fields("acme")
    assert "Stops sessions" in str(raised.value)
    assert "Stops work" in str(raised.value)


def test_priority_field_without_a_band_option_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, _org_nodes(bands=("Urgent", "High", "Medium")))
    with pytest.raises(fields.FieldError, match="Low"):
        fields.org_fields("acme")


def _issue(monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> None:
    issue = {
        "id": "I_1",
        "author": {"__typename": "User", "login": "alex"},
        "authorAssociation": "MEMBER",
        "issueDependenciesSummary": {"blocking": 0},
        "closedByPullRequestsReferences": {"totalCount": 0},
        "issueFieldValues": {"nodes": []},
        "subIssues": {"nodes": []},
        **overrides,
    }

    def graphql(query: str, variables: dict[str, Any]) -> object:
        assert variables["n"] == 7
        return {"repository": {"issue": issue}}

    monkeypatch.setattr(api, "graphql", graphql)


@pytest.mark.parametrize(
    ("author", "association", "external"),
    [
        ({"__typename": "User", "login": "stranger"}, "NONE", True),
        ({"__typename": "User", "login": "contributor"}, "CONTRIBUTOR", True),
        ({"__typename": "Bot", "login": "renovate"}, "NONE", False),
        ({"__typename": "User", "login": "alex"}, "MEMBER", False),
        (None, "NONE", False),
    ],
)
def test_external_reporter_is_a_non_bot_outside_the_org(
    monkeypatch: pytest.MonkeyPatch,
    author: dict[str, Any] | None,
    association: str,
    external: bool,
) -> None:
    _issue(monkeypatch, author=author, authorAssociation=association)
    assert fields.issue_state("acme/repo", 7).facts.external is external


def test_issue_state_reads_stored_fields_blockers_and_open_pr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = [
        {
            "__typename": "IssueFieldMultiSelectValue",
            "field": {"name": "Priority flags"},
            "options": [{"name": "Costly"}],
        },
        {
            "__typename": "IssueFieldNumberValue",
            "field": {"name": "Times seen"},
            "value": 3,
        },
        {
            "__typename": "IssueFieldSingleSelectValue",
            "field": {"name": "Priority"},
            "name": "High",
        },
        {"__typename": "IssueFieldDateValue"},
    ]
    _issue(
        monkeypatch,
        issueDependenciesSummary={"blocking": 2},
        closedByPullRequestsReferences={"totalCount": 1},
        issueFieldValues={"nodes": values},
    )
    state = fields.issue_state("acme/repo", 7)
    assert state.id == "I_1"
    assert state.band == "High"
    assert state.facts == Facts(
        flags=frozenset({"Costly"}), times_seen=3, blocking_open=2, open_pr=True
    )


class _Github:
    """A fake GitHub serving the org fields and one issue, recording mutations."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, **issue: Any) -> None:
        self.mutations: list[tuple[str, dict[str, Any]]] = []
        self.issue = issue
        monkeypatch.setattr(api, "graphql", self.graphql)

    def graphql(self, query: str, variables: dict[str, Any]) -> object:
        if "issueFields(first" in query:
            return {"organization": {"issueFields": {"nodes": _org_nodes()}}}
        if "mutation" in query:
            self.mutations.append((query, variables))
            return {"createIssue": {"issue": {"number": 9, "url": "https://x/9"}}}
        if "issueTypes" in query and "mutation" not in query:
            return {
                "repository": {
                    "id": "R_1",
                    "issueTypes": {"nodes": [{"id": "T_bug", "name": "Bug"}]},
                    "labels": {"nodes": [{"id": "L_a", "name": "idea"}]},
                }
            }
        state = {
            "id": "I_1",
            "author": {"__typename": "User"},
            "authorAssociation": "MEMBER",
            "issueDependenciesSummary": {"blocking": 0},
            "closedByPullRequestsReferences": {"totalCount": 0},
            "issueFieldValues": {"nodes": self.issue.get("values", [])},
            "subIssues": {"nodes": self.issue.get("subs", [])},
        }
        return {"repository": {"issue": state}}


def test_rescore_writes_flags_and_band_in_one_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    github = _Github(monkeypatch)
    result = fields.rescore(
        "acme/repo", 7, flags=frozenset({"Costly", "Every session"})
    )
    assert (result.raw, result.band) == (75, "High")
    assert len(github.mutations) == 1
    assert github.mutations[0][1]["v"] == [
        {
            "fieldId": "f-flags",
            "multiSelectOptionIds": ["opt-Costly", "opt-Every session"],
        },
        {"fieldId": "f-priority", "singleSelectOptionId": "opt-High"},
    ]


def _sub(state: str, effort: str | None) -> dict[str, Any]:
    values = [
        {
            "__typename": "IssueFieldSingleSelectValue",
            "field": {"name": "Effort"},
            "name": effort,
        }
    ]
    return {"state": state, "issueFieldValues": {"nodes": values if effort else []}}


def test_issue_state_reads_effort_inputs_and_open_sub_issue_efforts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = [
        {
            "__typename": "IssueFieldNumberValue",
            "field": {"name": "Est lines"},
            "value": 250,
        },
        {
            "__typename": "IssueFieldMultiSelectValue",
            "field": {"name": "Effort flags"},
            "options": [{"name": "Agent only"}],
        },
        {
            "__typename": "IssueFieldSingleSelectValue",
            "field": {"name": "Effort"},
            "name": "Medium",
        },
    ]
    subs = [_sub("OPEN", "High"), _sub("CLOSED", "High"), _sub("OPEN", None)]
    _issue(
        monkeypatch,
        issueFieldValues={"nodes": values},
        subIssues={"nodes": subs},
    )
    state = fields.issue_state("acme/repo", 7)
    assert state.effort == "Medium"
    assert state.facts.lines == 250
    assert state.facts.effort_flags == frozenset({"Agent only"})
    assert state.facts.sub_efforts == ("High",)


def test_rescore_writes_effort_inputs_and_band(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    github = _Github(monkeypatch)
    fields.rescore(
        "acme/repo",
        7,
        effort=fields.EffortInputs(500, frozenset({"Agent only"})),
    )
    assert github.mutations[0][1]["v"][1:] == [
        {"fieldId": "f-lines", "numberValue": 500},
        {"fieldId": "f-eflags", "multiSelectOptionIds": ["opt-Agent only"]},
        {"fieldId": "f-effort", "singleSelectOptionId": "opt-High"},
    ]


def test_rescore_keeps_effort_of_an_issue_without_effort_inputs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    github = _Github(monkeypatch)
    fields.rescore("acme/repo", 7, times_seen=1)
    written = [v["fieldId"] for _, m in github.mutations for v in m["v"]]
    assert written == ["f-priority"]


def test_rescore_parent_takes_highest_open_sub_issue_effort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    github = _Github(monkeypatch, subs=[_sub("OPEN", "Low"), _sub("OPEN", "Medium")])
    fields.rescore("acme/repo", 7)
    assert github.mutations[0][1]["v"][1:] == [
        {"fieldId": "f-effort", "singleSelectOptionId": "opt-Medium"}
    ]


def test_rescore_effort_flags_without_lines_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Github(monkeypatch)
    with pytest.raises(ValueError, match="--lines"):
        fields.rescore(
            "acme/repo", 7, effort=fields.EffortInputs(None, frozenset({"Agent only"}))
        )


def test_rescore_writes_nothing_when_nothing_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = [
        {
            "__typename": "IssueFieldMultiSelectValue",
            "field": {"name": "Priority flags"},
            "options": [{"name": "Costly"}],
        },
        {
            "__typename": "IssueFieldSingleSelectValue",
            "field": {"name": "Priority"},
            "name": "High",
        },
    ]
    github = _Github(monkeypatch, values=values)
    assert fields.rescore("acme/repo", 7, times_seen=1).band == "High"
    assert github.mutations == []


def test_rescore_raises_times_seen_only_upwards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = [
        {
            "__typename": "IssueFieldNumberValue",
            "field": {"name": "Times seen"},
            "value": 5,
        },
    ]
    github = _Github(monkeypatch, values=values)
    fields.rescore("acme/repo", 7, times_seen=3)
    written = [value["fieldId"] for _, sent in github.mutations for value in sent["v"]]
    assert "f-seen" not in written


def test_create_issue_sends_issue_fields_type_and_labels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    github = _Github(monkeypatch)
    url, result = fields.create_issue(
        "acme/repo",
        fields.NewIssue(
            "Title", "Body", "Bug", ["idea"], frozenset({"Harm"}), None, 50
        ),
    )
    assert (url, result.band) == ("https://x/9", "Urgent")
    sent = github.mutations[0][1]["input"]
    assert sent["repositoryId"] == "R_1"
    assert (sent["issueTypeId"], sent["labelIds"]) == ("T_bug", ["L_a"])
    assert sent["issueFields"] == [
        {"fieldId": "f-flags", "multiSelectOptionIds": ["opt-Harm"]},
        {"fieldId": "f-priority", "singleSelectOptionId": "opt-Urgent"},
        {"fieldId": "f-lines", "numberValue": 50},
        {"fieldId": "f-effort", "singleSelectOptionId": "opt-Low"},
    ]
