"""Tests for ``issue discover``."""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Any

from conftest import run_capturing_exit

from llm_prompts.cli import main
from llm_prompts.github import api
from llm_prompts.issues import discover

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_qualifiers_skip_other_hosts() -> None:
    patterns = ["github.com/acme/*", "https://github.com/acme/tool", "gitlab.com/x/*"]
    assert discover.qualifiers(patterns) == ["org:acme", "repo:acme/tool"]


def test_own_prs_drop_queued_prs(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    def fake(_query: str, variables: dict[str, Any]) -> dict[str, Any]:
        seen.append(variables)
        node = {
            "repository": {"nameWithOwner": "acme/a"},
            "title": "t",
            "updatedAt": "2026-01-05",
        }
        return {
            "search": {
                "nodes": [
                    {**node, "number": 1, "url": "u1", "mergeQueueEntry": None},
                    {**node, "number": 2, "url": "u2", "mergeQueueEntry": {"id": "x"}},
                ]
            }
        }

    monkeypatch.setattr(api, "graphql", fake)
    monkeypatch.setattr(api, "login", lambda: "me")
    prs = discover.own_prs(["github.com/acme/*"])
    assert [pr["number"] for pr in prs] == [1]
    assert prs[0]["updatedAt"] == "2026-01-05"
    assert "author:me org:acme" in seen[0]["q"]


def _issue(
    number: int, created: str, score: float | None, pulls: int = 0
) -> dict[str, Any]:
    values = [{"field": {"name": "Priority score"}, "value": score}] if score else []
    return {
        "repository": {"nameWithOwner": "acme/a"},
        "number": number,
        "url": f"u{number}",
        "title": "t",
        "createdAt": created,
        "updatedAt": "2026-02-01",
        "issueFieldValues": {"nodes": values},
        "closedByPullRequestsReferences": {"nodes": [{"number": 9}] * pulls},
    }


def test_own_issues_sorted_and_filtered(monkeypatch: pytest.MonkeyPatch) -> None:
    nodes = [
        _issue(1, "2026-01-02", None),
        _issue(2, "2026-01-01", None),
        _issue(3, "2026-01-03", 5),
        _issue(4, "2026-01-04", 9),
        _issue(5, "2026-01-01", 99, pulls=1),
    ]
    seen: list[str] = []

    def fake(query: str, _variables: dict[str, Any]) -> dict[str, Any]:
        seen.append(query)
        return {"search": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}

    monkeypatch.setattr(api, "graphql", fake)
    monkeypatch.setattr(discover, "has_priority_fields", lambda _owner: True)
    found = discover.own_issues(["github.com/acme/*"])
    assert [issue["number"] for issue in found] == [4, 3, 2, 1]
    assert found[0]["updatedAt"] == "2026-02-01"
    assert "Priority score" not in seen[0]


def test_own_issues_follow_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = iter([(True, 1), (False, 2)])

    def fake(_query: str, variables: dict[str, Any]) -> dict[str, Any]:
        more, number = next(pages)
        assert variables["after"] == (None if number == 1 else "c")
        info = {"hasNextPage": more, "endCursor": "c"}
        return {
            "search": {"nodes": [_issue(number, "2026-01-01", 1)], "pageInfo": info}
        }

    monkeypatch.setattr(api, "graphql", fake)
    monkeypatch.setattr(discover, "has_priority_fields", lambda _owner: True)
    assert len(discover.own_issues(["github.com/acme/*"])) == 2


def test_own_issues_without_priority_fields_skips_field_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    def fake(query: str, _variables: dict[str, Any]) -> dict[str, Any]:
        seen.append(query)
        return {
            "search": {
                "nodes": [_issue(1, "2026-01-02", None)],
                "pageInfo": {"hasNextPage": False},
            }
        }

    monkeypatch.setattr(api, "graphql", fake)
    monkeypatch.setattr(discover, "has_priority_fields", lambda _owner: False)
    assert len(discover.own_issues(["github.com/acme/*"])) == 1
    assert "issueFieldValues" not in seen[0]


def test_command_prints_json(
    monkeypatch: pytest.MonkeyPatch,
    isolated_config_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[work]\nown_repos = ["github.com/acme/*"]\n', encoding="utf-8"
    )
    monkeypatch.setattr(discover, "own_prs", lambda patterns: [{"number": 3}])
    monkeypatch.setattr(discover, "own_issues", lambda patterns: [{"number": 4}])
    monkeypatch.setattr(sys, "argv", ["fai-prompts", "issue", "discover", "--json"])
    assert run_capturing_exit(main) in (0, None)
    assert json.loads(capsys.readouterr().out) == {
        "prs": [{"number": 3}],
        "issues": [{"number": 4}],
    }
