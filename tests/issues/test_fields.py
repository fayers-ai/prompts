"""Tests for the GitHub issue fields of the priority score."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from llm_prompts.github import api
from llm_prompts.issues import fields, score
from llm_prompts.issues.remote import values
from llm_prompts.issues.score import EFFORT_FLAG_NAMES, FLAG_NAMES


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


def test_extra_option_is_ignored_and_logged(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _serve(monkeypatch, _org_nodes(flags=(*FLAG_NAMES, "Slows merge flow")))
    found = fields.org_fields("acme")
    assert "Slows merge flow" not in found.flag_options
    assert "Slows merge flow" in capsys.readouterr().err


def test_missing_option_fails_only_when_a_write_needs_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kept = tuple(name for name in FLAG_NAMES if name != "Stops sessions")
    _serve(monkeypatch, _org_nodes(flags=kept, bands=("Urgent", "High", "Medium")))
    found = fields.org_fields("acme")
    assert found.flag_options["Harm"] == "opt-Harm"
    with pytest.raises(fields.FieldError, match="Stops sessions"):
        found.flag_options["Stops sessions"]
    with pytest.raises(fields.FieldError, match="Low"):
        found.band_options["Low"]


def _flags(*names: str) -> dict[str, Any]:
    return {
        "__typename": "IssueFieldMultiSelectValue",
        "field": {"name": "Priority flags"},
        "options": [{"name": name} for name in names],
    }


def _issue(monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> None:
    issue = {
        "id": "I_1",
        "author": {"__typename": "User", "login": "alex"},
        "createdAt": "2020-01-01T00:00:00+00:00",
        "comments": {"totalCount": 0},
        "reactions": {"totalCount": 0},
        "blockedBy": {"nodes": []},
        "blocking": {"nodes": []},
        "parent": None,
        "issueFieldValues": {"nodes": []},
        "subIssues": {"nodes": []},
        **overrides,
    }

    def graphql(query: str, variables: dict[str, Any]) -> object:
        assert variables["n"] == 7
        return {"repository": {"issue": issue}}

    monkeypatch.setattr(api, "graphql", graphql)


def test_bot_authored_issue_gets_no_score(monkeypatch: pytest.MonkeyPatch) -> None:
    _issue(monkeypatch, author={"__typename": "Bot", "login": "renovate"})
    with pytest.raises(ValueError, match="bot"):
        fields.issue_state("acme/repo", 7)


def test_issue_state_reads_stored_fields_activity_and_relations(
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
        comments={"totalCount": 2},
        reactions={"totalCount": 1},
        blockedBy={"nodes": [{"state": "OPEN"}]},
        blocking={
            "nodes": [
                {"state": "OPEN", "issueFieldValues": {"nodes": [_flags("Harm")]}}
            ]
        },
        issueFieldValues={"nodes": values},
    )
    state = fields.issue_state("acme/repo", 7)
    assert state.id == "I_1"
    assert state.band == "High"
    facts = state.facts
    assert (facts.flags, facts.times_seen, facts.comments, facts.reactions) == (
        frozenset({"Costly"}),
        3,
        2,
        1,
    )
    assert (facts.blocked_by_open, facts.blocked_bases) == (True, (100,))


def test_sub_issue_value_is_its_full_score(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC).isoformat()
    child = {
        "state": "OPEN",
        "createdAt": now,
        "comments": {"totalCount": 100},
        "reactions": {"totalCount": 0},
        "blockedBy": {"nodes": [{"state": "OPEN"}]},
        "blocking": {"nodes": []},
        "issueFieldValues": {"nodes": [_flags("Harm")]},
    }
    _issue(monkeypatch, subIssues={"nodes": [child]})
    expected = score.score(
        score.Facts(frozenset({"Harm"}), comments=100, blocked_by_open=True)
    ).value
    assert fields.issue_state("acme/repo", 7).facts.child_values == (expected,)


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
        state: dict[str, Any] = {
            "id": "I_1",
            "author": {"__typename": "User"},
            "createdAt": "2020-01-01T00:00:00+00:00",
            "comments": {"totalCount": 0},
            "reactions": {"totalCount": 0},
            "blockedBy": {"nodes": []},
            "blocking": {"nodes": []},
            "parent": None,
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
    assert (result.value, result.band) == (49.5, "High")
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
    return {
        "state": state,
        "createdAt": datetime.now(UTC).isoformat(),
        "comments": {"totalCount": 0},
        "reactions": {"totalCount": 0},
        "blockedBy": {"nodes": []},
        "blocking": {"nodes": []},
        "issueFieldValues": {"nodes": values if effort else []},
    }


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
            "options": [{"name": "Costly"}, {"name": "Every session"}],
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
    url = fields.create_issue(
        "acme/repo",
        fields.NewIssue(
            "Title", "Body", "Bug", ["idea"], frozenset({"Harm"}), None, 50
        ),
    )
    assert url == "https://x/9"
    sent = github.mutations[0][1]["input"]
    assert sent["repositoryId"] == "R_1"
    assert (sent["issueTypeId"], sent["labelIds"]) == ("T_bug", ["L_a"])
    assert sent["issueFields"] == [
        {"fieldId": "f-flags", "multiSelectOptionIds": ["opt-Harm"]},
        {"fieldId": "f-lines", "numberValue": 50},
    ]


def _nested(
    monkeypatch: pytest.MonkeyPatch,
    top: dict[str, Any],
    below: list[dict[str, Any]],
) -> None:
    """Serve ``top`` as the only sub-issue and ``below`` as its sub-issues."""
    top["id"] = "S_top"
    _issue(monkeypatch, subIssues={"nodes": [top]})
    issue_query = api.graphql

    def graphql(query: str, variables: dict[str, Any]) -> object:
        if variables.get("id") == "S_top":
            return {"node": {"subIssues": {"nodes": below}}}
        return issue_query(query, variables)

    monkeypatch.setattr(api, "graphql", graphql)


def _deep(state: str = "OPEN") -> list[dict[str, Any]]:
    leaf = _sub(state, "High")
    leaf["id"] = "S_leaf"
    leaf["issueFieldValues"]["nodes"].append(_flags("Harm"))
    return [leaf]


def _with_child(effort: str | None = None) -> dict[str, Any]:
    sub = _sub("OPEN", effort)
    sub["subIssues"] = {"totalCount": 1}
    return sub


def test_nested_sub_issue_counts_in_score(monkeypatch: pytest.MonkeyPatch) -> None:
    _nested(monkeypatch, _with_child(), _deep())
    facts = fields.issue_state("acme/repo", 7).facts
    assert facts.child_values[0] > score.score(score.Facts(frozenset())).value


def test_nested_sub_issue_counts_in_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    _nested(monkeypatch, _with_child("Low"), _deep())
    assert fields.issue_state("acme/repo", 7).facts.sub_efforts == ("High",)


def test_closed_nested_sub_issue_does_not_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    middle = _with_child("Low")
    middle["issueFieldValues"]["nodes"].append(_flags("Costly"))
    _nested(monkeypatch, middle, _deep("CLOSED"))
    facts = fields.issue_state("acme/repo", 7).facts
    assert facts.sub_efforts == ("Low",)
    alone = {**middle, "subIssues": {"nodes": []}}
    assert facts.child_values == (values.child_value(alone),)


def test_sub_issue_with_open_children_without_effort_keeps_its_own() -> None:
    middle = _with_child("Low")
    middle["subIssues"] = {"nodes": [_sub("OPEN", None)]}
    assert values.sub_efforts([middle]) == ("Low",)


def test_expand_subs_fetches_each_issue_once_so_a_cycle_ends() -> None:
    a = {"id": "A", "state": "OPEN", "subIssues": {"totalCount": 1}}
    b = {"id": "B", "state": "OPEN", "subIssues": {"totalCount": 1}}
    fetched: list[str] = []

    def fetch(node_id: str) -> dict[str, Any]:
        fetched.append(node_id)
        other = {"A": b, "B": a}[node_id]
        return {"nodes": [{**other, "subIssues": {"totalCount": 1}}]}

    values.expand_subs([a], fetch)
    assert fetched == ["A", "B"]
