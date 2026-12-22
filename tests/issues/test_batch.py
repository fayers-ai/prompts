"""Tests for the batch scorer."""

from __future__ import annotations

from dataclasses import astuple, dataclass
from datetime import date
import re
import subprocess
import threading
from typing import Any, cast

import pytest

from llm_prompts.github import api
from llm_prompts.issues import score
from llm_prompts.issues.org import nodes as org_nodes
from llm_prompts.issues.remote import batch, single
from llm_prompts.issues.remote.plan import dates_only

TODAY = date(2026, 1, 10)
ORG_NODES = [
    {"__typename": "IssueFieldNumber", "id": "f-ps", "name": "Priority score"},
    {"__typename": "IssueFieldNumber", "id": "f-es", "name": "Effort score"},
    {
        "__typename": "IssueFieldSingleSelect",
        "id": "f-p",
        "name": "Priority",
        "options": [{"id": f"p-{b}", "name": b} for b, _ in score.BANDS],
    },
    {
        "__typename": "IssueFieldSingleSelect",
        "id": "f-e",
        "name": "Effort",
        "options": [{"id": f"e-{b}", "name": b} for b, _ in score.EFFORT_BANDS],
    },
    {"__typename": "IssueFieldDate", "id": "f-start", "name": "Start date"},
    {"__typename": "IssueFieldNumber", "id": "f-taken", "name": "Days taken"},
    {"__typename": "IssueFieldDate", "id": "f-target", "name": "Target date"},
]


def _values(**named: Any) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    for key, value in named.items():
        name = key.replace("_", " ")
        field = {"field": {"name": name}}
        if name == "Priority flags":
            nodes.append(
                {
                    **field,
                    "__typename": "IssueFieldMultiSelectValue",
                    "options": [{"name": n} for n in value],
                }
            )
        elif name in ("Est lines", "Start date"):
            nodes.append(
                {**field, "__typename": "IssueFieldNumberValue", "value": value}
            )
        else:
            nodes.append(
                {**field, "__typename": "IssueFieldSingleSelectValue", "name": value}
            )
    return nodes


GOOD_BODY = "## Problem\n\nIt breaks.\n\n## Success criteria\n\n- Works.\n"


@dataclass
class Extra:
    """Optional parts of a built issue node."""

    lines: int = 10
    values: list[dict[str, Any]] | None = None
    author: str = "User"
    status: str | None = "Todo"
    closed: str | None = None
    login: str = ""
    body: str = GOOD_BODY


def _node(number: int, flags: list[str], extra: Extra | None = None) -> dict[str, Any]:
    lines, values, author, status, closed, login, body = astuple(extra or Extra())
    return {
        "id": f"id{number}",
        "number": number,
        "author": {"__typename": author, "login": login},
        "createdAt": "2026-01-01T00:00:00Z",
        "closedAt": closed,
        "comments": {"totalCount": 0},
        "reactions": {"totalCount": 0},
        "body": body,
        "labels": {"nodes": []},
        "blockedBy": {"nodes": []},
        "blocking": {"nodes": []},
        "parent": None,
        "subIssues": {"nodes": []},
        "projectItems": {
            "nodes": [
                {
                    "project": {"number": 1, "owner": {"login": "acme"}},
                    "fieldValueByName": {"name": status},
                }
            ]
        },
        "issueFieldValues": {
            "nodes": [
                *_values(Priority_flags=flags, Est_lines=lines),
                *(values or []),
            ]
        },
    }


CHILD = {**_node(9, []), "state": "OPEN"}


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    seen: dict[str, list[Any]] = {
        "writes": [],
        "requests": [],
        "mutations": [],
        "sub_reads": [],
        "list_reads": [],
        "closed_reads": [],
    }
    issues: dict[str, list[dict[str, Any]]] = {"OPEN": [], "CLOSED": []}
    seen["issues"] = issues  # type: ignore[assignment]

    def graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if query == org_nodes.ORG_FIELDS:
            return {"organization": {"issueFields": {"nodes": ORG_NODES}}}
        if query.lstrip().startswith("mutation"):
            seen["mutations"].append(query)
            seen["writes"] += [
                (variables[f"i{n}"], variables[f"v{n}"])
                for n in range(len(variables) // 2)
            ]
            return {}
        if query == batch.SUB_ISSUES:
            seen["sub_reads"].append(query)
            return {"node": {"subIssues": {"nodes": [CHILD]}}}
        if query == single.ONE_ISSUE:
            node = next(
                n
                for nodes in issues.values()
                for n in nodes
                if n["number"] == variables["n"]
            )
            return {"repository": {"labels": {"nodes": []}, "issue": node}}
        if query in (single.LIGHT_ISSUES, single.CLOSED_ISSUES):
            closed = query == single.CLOSED_ISSUES
            if closed:
                seen["closed_reads"].append(variables)
            nodes = issues["CLOSED" if closed else "OPEN"]
            page = {"pageInfo": {"hasNextPage": False}, "nodes": nodes}
            return {"repository": {"issues": page}}
        seen["list_reads"].append(query)
        page = {"pageInfo": {"hasNextPage": False}, "nodes": issues["OPEN"]}
        return {"repository": {"labels": {"nodes": []}, "issues": page}}

    monkeypatch.setattr(api, "graphql", graphql)
    monkeypatch.setattr(api, "request", lambda *a: seen["requests"].append(a))
    return seen


def test_run_without_write_prints_ranked_lines_only(calls: dict[str, Any]) -> None:
    calls["issues"]["OPEN"] += [_node(1, []), _node(2, ["Costly"], Extra(author="Bot"))]
    lines = batch.run(["acme/app"], write=False, today=TODAY)
    assert [line.split()[0] for line in lines] == ["acme/app#1"]
    assert calls["writes"] == []
    assert calls["requests"] == []


def test_run_writes_scores_bands_and_the_needs_flags_label(
    calls: dict[str, Any],
) -> None:
    calls["issues"]["OPEN"].append(_node(1, []))
    batch.run(["acme/app"], write=True, today=TODAY)
    [(issue_id, values)] = calls["writes"]
    ids = {v["fieldId"]: v for v in values}
    assert issue_id == "id1"
    assert ids["f-es"]["numberValue"] == score.effort_points(
        score.Facts(frozenset(), lines=10)
    )
    assert ids["f-e"]["singleSelectOptionId"] == "e-Low"
    assert "f-ps" in ids
    assert "f-p" in ids
    assert [r[1] for r in calls["requests"]] == [
        "/repos/acme/app/labels",
        "/repos/acme/app/issues/1/labels",
    ]


def test_run_writes_many_issues_in_one_mutation(calls: dict[str, Any]) -> None:
    calls["issues"]["OPEN"] += [_node(n, []) for n in (1, 2, 3)]
    batch.run(["acme/app"], write=True, today=TODAY)
    assert {w[0] for w in calls["writes"]} == {"id1", "id2", "id3"}
    assert len(calls["mutations"]) == 1


def test_sub_issues_are_read_only_for_issues_that_have_some(
    calls: dict[str, Any],
) -> None:
    parent = _node(1, [])
    parent["subIssues"] = {"totalCount": 1}
    calls["issues"]["OPEN"] += [parent, _node(2, [])]
    items, _ = batch.read_repo("acme/app")
    assert len(calls["sub_reads"]) == 1
    assert {i.number: i.node["subIssues"]["nodes"] for i in items} == {
        1: [CHILD],
        2: [],
    }


def _serve_nested(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Serve one open sub-issue, id9, that has an open sub-issue of its own."""
    leaf = {**_node(10, []), "state": "OPEN"}
    middle = {**CHILD, "subIssues": {"totalCount": 1}}
    served = api.graphql

    def graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if query == batch.SUB_ISSUES:
            below = {"id9": [leaf]}.get(variables["id"], [middle])
            return {"node": {"subIssues": {"nodes": below}}}
        return cast("dict[str, Any]", served(query, variables))

    monkeypatch.setattr(api, "graphql", graphql)
    return leaf


def test_read_repo_loads_the_sub_issues_of_sub_issues(
    calls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    parent = _node(1, [])
    parent["subIssues"] = {"totalCount": 1}
    calls["issues"]["OPEN"].append(parent)
    leaf = _serve_nested(monkeypatch)
    items, _ = batch.read_repo("acme/app")
    middle = items[0].node["subIssues"]["nodes"][0]
    assert middle["subIssues"]["nodes"] == [leaf]


def test_single_issue_read_loads_the_sub_issues_of_sub_issues(
    calls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    middle = {**CHILD, "subIssues": {"totalCount": 1}}
    parent = _node(1, [])
    parent["subIssues"] = {"nodes": [middle]}
    calls["issues"]["OPEN"].append(parent)
    leaf = _serve_nested(monkeypatch)
    item, _ = single.read_one("acme/app", 1)
    assert item is not None
    assert middle["subIssues"]["nodes"] == [leaf]


def test_issue_with_no_sub_issues_scores_from_the_list_page_count(
    calls: dict[str, Any],
) -> None:
    node = _node(1, [])
    node["subIssues"] = {"totalCount": 0}
    calls["issues"]["OPEN"].append(node)
    items, _ = batch.read_repo("acme/app")
    assert calls["sub_reads"] == []
    assert items[0].facts.sub_efforts == ()


def test_run_writes_only_changed_values(calls: dict[str, Any]) -> None:
    item = batch._item("acme/app", _node(1, ["Costly"]))
    stored = _values(Priority=item.result.band, Effort=item.facts.effort)
    node = _node(1, ["Costly"], Extra(values=stored))
    calls["issues"]["OPEN"].append(node)
    batch.run(["acme/app"], write=True, today=TODAY)
    [(_, values)] = calls["writes"]
    assert {v["fieldId"] for v in values} == {"f-ps", "f-es"}


def _stored_number(name: str, value: float | str) -> dict[str, Any]:
    return {
        "__typename": "IssueFieldNumberValue"
        if isinstance(value, float)
        else "IssueFieldDateValue",
        "field": {"name": name},
        "value": value,
    }


def test_single_issue_run_reads_and_writes_only_that_issue(
    calls: dict[str, Any],
) -> None:
    calls["issues"]["OPEN"] += [_node(1, ["Costly"]), _node(2, [])]
    lines = batch.run(["acme/app"], write=True, number=2, today=TODAY)
    assert [line.split()[0] for line in lines] == ["acme/app#2"]
    assert calls["list_reads"] == []
    assert {w[0] for w in calls["writes"]} == {"id2"}


def test_single_issue_run_shifts_only_the_dates_that_change(
    calls: dict[str, Any],
) -> None:
    ranked_first = _node(
        1,
        [],
        Extra(
            values=[
                _stored_number("Priority score", 50.0),
                _stored_number("Target date", "2026-01-20"),
            ]
        ),
    )
    settled = _node(
        3,
        [],
        Extra(
            values=[
                _stored_number("Priority score", 1.0),
                _stored_number("Target date", "2026-01-11"),
            ]
        ),
    )
    calls["issues"]["OPEN"] += [ranked_first, _node(2, ["Costly"]), settled]
    batch.run(["acme/app"], write=True, dates=True, number=2, today=TODAY)
    by_issue = {i: {v["fieldId"]: v for v in vs} for i, vs in calls["writes"]}
    assert calls["list_reads"] == []
    assert by_issue["id1"]["f-target"]["dateValue"] == "2026-01-11"
    assert "f-ps" not in by_issue["id1"]
    assert "id3" not in by_issue
    assert "f-target" in by_issue["id2"]


def test_single_closed_issue_run_writes_only_days_taken(
    calls: dict[str, Any],
) -> None:
    closed = _node(
        4,
        [],
        Extra(
            closed="2026-01-05T00:00:00Z",
            values=[_stored_number("Start date", "2026-01-01")],
        ),
    )
    calls["issues"]["CLOSED"].append(closed)
    batch.run(["acme/app"], write=True, dates=True, number=4, today=TODAY)
    assert calls["list_reads"] == []
    [(issue_id, [value])] = calls["writes"]
    assert (issue_id, value) == ("id4", {"fieldId": "f-taken", "numberValue": 4})


def test_single_issue_write_without_dates_plans_no_dates(
    calls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_read(repo: str) -> list[Any]:
        raise AssertionError("read the other issues")

    monkeypatch.setattr(single, "read_stored", no_read)
    calls["issues"]["OPEN"] += [_node(1, []), _node(2, ["Costly"])]
    batch.run(["acme/app"], write=True, number=2, today=TODAY)
    [(issue_id, values)] = calls["writes"]
    assert issue_id == "id2"
    assert {v["fieldId"] for v in values}.isdisjoint({"f-start", "f-target"})


def test_dates_only_plans_dates_from_stored_scores_and_scores_nothing(
    calls: dict[str, Any],
) -> None:
    stored_values = Extra(
        values=[_stored_number("Priority score", 50.0)],
        status="In Progress",
    )
    calls["issues"]["OPEN"] += [_node(1, [], stored_values), _node(2, ["Costly"])]
    lines = dates_only.run(["acme/app"], today=TODAY)
    by_issue = {i: {v["fieldId"]: v for v in vs} for i, vs in calls["writes"]}
    assert by_issue["id1"]["f-start"]["dateValue"] == "2026-01-10"
    assert "f-target" in by_issue["id2"]
    written = {f for fields_ in by_issue.values() for f in fields_}
    assert written <= {"f-start", "f-target", "f-taken"}
    assert calls["requests"] == []
    assert lines == ["acme/app#1 dates", "acme/app#2 dates"]


def test_dates_only_writes_days_taken_of_recently_closed_issues(
    calls: dict[str, Any],
) -> None:
    calls["issues"]["CLOSED"].append(
        _node(
            4,
            [],
            Extra(
                closed="2026-01-05T00:00:00Z",
                values=[_stored_number("Start date", "2026-01-01")],
            ),
        )
    )
    dates_only.run(["acme/app"], today=TODAY)
    assert calls["writes"] == [("id4", [{"fieldId": "f-taken", "numberValue": 4}])]


def test_recently_closed_asks_github_only_for_issues_updated_since_the_cutoff(
    calls: dict[str, Any],
) -> None:
    dates_only.run(["acme/app"], today=TODAY)
    assert calls["closed_reads"][0]["since"] == "2025-12-27T00:00:00Z"
    assert calls["list_reads"] == []


def test_recently_closed_skips_issues_closed_before_the_cutoff(
    calls: dict[str, Any],
) -> None:
    calls["issues"]["CLOSED"].append(
        _node(
            4,
            [],
            Extra(
                closed="2025-12-01T00:00:00Z",
                values=[_stored_number("Start date", "2025-11-01")],
            ),
        )
    )
    dates_only.run(["acme/app"], today=TODAY)
    assert calls["writes"] == []


def test_read_closed_reads_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    closed = "2026-01-05T00:00:00Z"
    pages: dict[str | None, dict[str, Any]] = {
        None: {"pageInfo": {"hasNextPage": True, "endCursor": "c1"}, "nodes": [4]},
        "c1": {"pageInfo": {"hasNextPage": False}, "nodes": [5]},
    }

    def graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        page = dict(pages[variables["after"]])
        page["nodes"] = [_node(n, [], Extra(closed=closed)) for n in page["nodes"]]
        return {"repository": {"issues": page}}

    monkeypatch.setattr(api, "graphql", graphql)
    items = single.read_closed("acme/app", date(2025, 12, 27))
    assert [i.number for i in items] == [4, 5]


def test_recently_closed_reads_the_repos_in_parallel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    both_inside = threading.Barrier(2, timeout=5)

    def read(repo: str, cutoff: date) -> list[str]:
        both_inside.wait()
        return [repo]

    monkeypatch.setattr(single, "read_closed", read)
    read_all: list[Any] = single.recently_closed(["a/x", "b/y"], TODAY)
    assert read_all == ["a/x", "b/y"]


def test_read_stored_many_reads_the_repos_in_parallel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    both_inside = threading.Barrier(2, timeout=5)

    def read(repo: str) -> list[str]:
        both_inside.wait()
        return [repo]

    monkeypatch.setattr(single, "read_stored", read)
    read_all: list[Any] = single.read_stored_many(["a/x", "b/y"])
    assert read_all == ["a/x", "b/y"]


def test_dates_plan_targets_from_rank_order_and_start_in_progress(
    calls: dict[str, Any],
) -> None:
    calls["issues"]["OPEN"] += [
        _node(1, ["Costly"]),
        _node(2, [], Extra(status="In Progress")),
    ]
    batch.run(["acme/app"], write=True, dates=True, today=TODAY)
    by_issue = {i: {v["fieldId"]: v for v in vs} for i, vs in calls["writes"]}
    first, second = batch.rank(
        [batch._item("acme/app", n) for n in calls["issues"]["OPEN"]]
    )
    assert by_issue[f"id{first.number}"]["f-target"]["dateValue"] == "2026-01-11"
    assert by_issue[f"id{second.number}"]["f-target"]["dateValue"] == "2026-01-11"
    assert by_issue["id2"]["f-start"]["dateValue"] == "2026-01-10"


def test_dates_spread_unstarted_issues_over_parallel_lanes(
    calls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(batch, "configured", lambda name: 2)
    calls["issues"]["OPEN"] += [_node(n, []) for n in range(1, 9)]
    batch.run(["acme/app"], write=True, dates=True, today=TODAY)
    targets = {
        v["dateValue"]
        for _, vs in calls["writes"]
        for v in vs
        if v["fieldId"] == "f-target"
    }
    assert targets == {"2026-01-11"}


def test_dates_in_progress_issue_holds_its_lane_before_unstarted_issues(
    calls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(batch, "configured", lambda name: 1)
    big = 2000
    calls["issues"]["OPEN"] += [
        _node(1, [], Extra(status="In Progress", lines=big)),
        _node(2, [], Extra(lines=big)),
        _node(3, [], Extra(lines=big)),
    ]
    batch.run(["acme/app"], write=True, dates=True, today=TODAY)
    by_issue = {i: {v["fieldId"]: v for v in vs} for i, vs in calls["writes"]}
    targets = [by_issue[i]["f-target"]["dateValue"] for i in ("id2", "id3")]
    assert sorted(targets) == ["2026-01-11", "2026-01-12"]


def test_missing_field_is_skipped_with_a_log_line(
    calls: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    calls["issues"]["OPEN"].append(_node(1, ["Costly"]))
    ORG_NODES.pop()
    try:
        batch.run(["acme/app"], write=True, dates=True, today=TODAY)
    finally:
        ORG_NODES.append(
            {"__typename": "IssueFieldDate", "id": "f-target", "name": "Target date"}
        )
    assert "no issue field `Target date`" in capsys.readouterr().err


def _node_count(query: str) -> int:
    """Return the nodes GitHub counts for ``query``, from its ``first:`` limits."""
    bodies: dict[str, str] = {}
    for m in re.finditer(r"fragment (\w+) on \w+ \{", query):
        depth, end = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(query[end], 0)
            end += 1
        bodies[m[1]] = query[m.end() : end - 1]
    query = query[: query.index("fragment")]
    for _ in range(3):
        query = re.sub(r"\.\.\.(\w+)\b", lambda m: bodies[m[1]], query)
    query = re.sub(
        r"\(([^)]*)\)",
        lambda m: f"<{(re.search(r'first: (\d+)', m[1]) or [0, 1])[1]}>",
        query,
    )
    stack: list[int] = []
    pending, total, multiplier = 1, 0, 1
    for limit, brace in re.findall(r"<(\d+)>|([{}])", query):
        if limit:
            pending = int(limit)
        elif brace == "{":
            stack.append(pending)
            multiplier *= pending
            total += multiplier if pending > 1 else 0
            pending = 1
        else:
            multiplier //= stack.pop()
    return total


def test_repo_issues_page_stays_under_the_github_node_limit() -> None:
    assert _node_count(batch.REPO_ISSUES) < 500_000


def test_read_repo_halves_the_page_when_github_limits_the_query(
    calls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls["issues"]["OPEN"] += [_node(1, [])]
    inner = api.graphql
    sizes: list[int] = []

    def limited(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        match = re.search(r"issues\(\s*first: (\d+)", query)
        if match:
            sizes.append(int(match[1]))
            if int(match[1]) > 6:
                raise subprocess.CalledProcessError(
                    1,
                    ["POST", "/graphql"],
                    stderr="GraphQL: Resource limits for this query exceeded.",
                )
        result: dict[str, Any] = inner(query, variables)
        return result

    monkeypatch.setattr(api, "graphql", limited)
    items, _ = batch.read_repo("acme/app")
    assert [i.number for i in items] == [1]
    assert sizes == [25, 12, 6]


def test_read_repo_raises_other_graphql_errors(
    calls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        raise subprocess.CalledProcessError(1, ["POST", "/graphql"], stderr="boom")

    monkeypatch.setattr(api, "graphql", broken)
    with pytest.raises(subprocess.CalledProcessError):
        batch.read_repo("acme/app")


def test_preview_ranks_and_shows_current_and_previewed_values_without_writing(
    calls: dict[str, Any],
) -> None:
    stored_values: list[dict[str, Any]] = [
        {
            "field": {"name": "Priority score"},
            "__typename": "IssueFieldNumberValue",
            "value": 12.0,
        },
        {
            "field": {"name": "Priority"},
            "__typename": "IssueFieldSingleSelectValue",
            "name": "Low",
        },
        {
            "field": {"name": "Effort"},
            "__typename": "IssueFieldSingleSelectValue",
            "name": "High",
        },
        {
            "field": {"name": "Effort score"},
            "__typename": "IssueFieldNumberValue",
            "value": 99,
        },
    ]
    calls["issues"]["OPEN"] += [
        _node(1, []),
        _node(2, ["Costly"], Extra(values=stored_values)),
        _node(3, ["Costly"], Extra(author="Bot")),
    ]
    rows = batch.preview(["acme/app"])
    assert [row.item.number for row in rows] == [2, 1]
    changed = next(row for row in rows if row.item.number == 2)
    assert (changed.priority, changed.band, changed.effort) == (12.0, "Low", "High")
    assert changed.item.result.band != changed.band
    assert calls["writes"] == []
    assert calls["requests"] == []
    assert calls["mutations"] == []


def test_format_preview_shows_current_and_previewed_columns(
    calls: dict[str, Any],
) -> None:
    calls["issues"]["OPEN"].append(_node(1, []))
    [line] = batch.format_preview(batch.preview(["acme/app"]))
    item = batch.preview(["acme/app"])[0].item
    assert line.startswith("acme/app#1 ")
    assert f"priority=-->{item.result.value:.1f}" in line.replace(" ", "")
    assert f"band=-->{item.result.band}" in line.replace(" ", "")


def _sub(number: int, target: str | None, repo: str = "acme/app") -> dict[str, Any]:
    values = [_stored_number("Target date", target)] if target else []
    return {
        **_node(number, [], Extra(values=values)),
        "state": "OPEN",
        "repository": {"nameWithOwner": repo},
    }


def _parent(
    number: int, subs: list[dict[str, Any]], extra: Extra | None = None
) -> batch.Item:
    node = _node(number, [], extra)
    node["subIssues"] = {"nodes": subs}
    return batch._item("acme/app", node)


def test_parent_takes_no_lane_slot_and_spans_its_sub_issues() -> None:
    subs = [_sub(2, None), _sub(3, "2026-03-01", "acme/other")]
    items = [_parent(1, subs), batch._item("acme/app", _node(2, []))]
    wanted = batch._dates(items, TODAY)
    assert wanted["acme/app", 2] == {"Target date": "2026-01-11"}
    assert wanted["acme/app", 1] == {"Target date": "2026-03-01"}


def test_nested_parents_resolve_bottom_up() -> None:
    inner = _parent(2, [_sub(3, "2026-05-01")])
    inner.node["subIssues"]["nodes"][0]["repository"] = {"nameWithOwner": "acme/x"}
    outer = _parent(1, [_sub(2, None)])
    wanted = batch._dates([outer, inner], TODAY)
    assert wanted["acme/app", 1] == {"Target date": "2026-05-01"}


def test_parent_without_dated_sub_issues_is_scheduled_as_before() -> None:
    wanted = batch._dates([_parent(1, [_sub(2, None, "acme/other")])], TODAY)
    assert wanted["acme/app", 1] == {"Target date": "2026-01-11"}


def test_parent_takes_earliest_sub_issue_start_when_it_has_none() -> None:
    sub = _sub(2, "2026-02-01")
    sub["issueFieldValues"]["nodes"].append(_stored_number("Start date", "2026-01-20"))
    wanted = batch._dates([_parent(1, [sub])], TODAY)
    assert wanted["acme/app", 1] == {
        "Start date": "2026-01-20",
        "Target date": "2026-02-01",
    }


@pytest.mark.parametrize(
    ("login", "kept"),
    [
        ("fayers-ai-ci", True),
        ("fayers-ai-ci[bot]", True),
        ("renovate", False),
    ],
)
def test_only_allowed_bots_are_scored(
    calls: dict[str, Any], login: str, kept: bool
) -> None:
    calls["issues"]["OPEN"].append(_node(1, [], Extra(author="Bot", login=login)))
    items, _ = batch.read_repo("acme/app")
    assert [i.number for i in items] == ([1] if kept else [])


def _filing_calls(calls: dict[str, Any]) -> list[Any]:
    return [r for r in calls["requests"] if "needs-filing" in str(r)]


def test_issue_without_status_or_sections_gets_the_label_and_one_comment(
    calls: dict[str, Any],
) -> None:
    calls["issues"]["OPEN"].append(_node(1, ["Costly"], Extra(status=None, body="x")))
    batch.run(["acme/app"], write=True, today=TODAY)
    assert (
        "POST",
        "/repos/acme/app/issues/1/labels",
        {"labels": ["needs-filing"]},
    ) in calls["requests"]
    [comment] = [
        r
        for r in calls["requests"]
        if r[1] == "/repos/acme/app/issues/1/comments" and r[0] == "POST"
    ]
    body = comment[2]["body"]
    assert body.startswith("[LLM] <!-- needs-filing -->")
    for name in ("Status", "Problem section", "Success criteria section"):
        assert f"- {name}" in body


def test_empty_section_counts_as_missing(calls: dict[str, Any]) -> None:
    body = "## Problem\n\n## Success criteria\n\n- Works.\n"
    calls["issues"]["OPEN"].append(_node(1, ["Costly"], Extra(body=body)))
    batch.run(["acme/app"], write=True, today=TODAY)
    [comment] = [r for r in calls["requests"] if r[1].endswith("/comments")]
    assert "- Problem section" in comment[2]["body"]
    assert "Success criteria section" not in comment[2]["body"]


def test_complete_issue_gets_no_filing_label_or_comment(
    calls: dict[str, Any],
) -> None:
    calls["issues"]["OPEN"].append(_node(1, ["Costly"]))
    batch.run(["acme/app"], write=True, today=TODAY)
    assert _filing_calls(calls) == []
    assert not [r for r in calls["requests"] if r[1].endswith("/comments")]


def test_fixed_issue_loses_the_label_and_the_comment_says_complete(
    calls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    node = _node(1, ["Costly"])
    node["labels"] = {"nodes": [{"name": "needs-filing"}]}
    calls["issues"]["OPEN"].append(node)
    seen = calls["requests"]

    def request(
        method: str, path: str, payload: object = None
    ) -> list[dict[str, object]] | None:
        seen.append((method, path, payload))
        if method == "GET":
            return [{"id": 7, "body": "[LLM] <!-- needs-filing -->\nold"}]
        return None

    monkeypatch.setattr(api, "request", request)
    batch.run(["acme/app"], write=True, today=TODAY)
    assert ("DELETE", "/repos/acme/app/issues/1/labels/needs-filing", None) in seen
    [(_, path, payload)] = [r for r in seen if r[0] == "PATCH"]
    assert path == "/repos/acme/app/issues/comments/7"
    assert "complete" in payload["body"]
