"""Tests for the cached issue field query of an org."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from llm_prompts.github import api
from llm_prompts.issues import fields
from llm_prompts.issues.remote import batch

if TYPE_CHECKING:
    import pytest

NODES = [
    {"__typename": "IssueFieldSingleSelect", "id": "p", "name": "Priority"},
]


def test_the_org_fields_are_queried_once_per_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queried: list[str] = []

    def graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        queried.append(variables["o"])
        return {
            "repositoryOwner": {
                "__typename": "Organization",
                "issueFields": {"nodes": NODES},
            }
        }

    monkeypatch.setattr(api, "graphql", graphql)
    assert fields.has_priority_fields("acme")
    assert fields.has_priority_fields("acme")
    batch.Writer("acme")
    batch.Writer("other")
    assert queried == ["acme", "other"]
