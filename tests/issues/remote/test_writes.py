"""Tests for the batched field writes."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Any

from conftest import http_error

from llm_prompts.github import api
from llm_prompts.issues.remote import writes

if TYPE_CHECKING:
    from conftest import FakeGitHub
    import pytest


def test_set_many_halves_the_request_when_github_limits_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[int] = []

    def limited(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        count = len([k for k in variables if k.startswith("i")])
        sent.append(count)
        if count > 6:
            raise subprocess.CalledProcessError(
                1,
                ["POST", "/graphql"],
                stderr="GraphQL: Resource limits for this query exceeded.",
            )
        return {}

    monkeypatch.setattr(api, "graphql", limited)
    writes.set_many(
        [(f"id{n}", [{"fieldId": "f"}]) for n in range(20)], sleep=lambda _s: None
    )
    assert sent == [20, 12, 6, 6, 6, 2]


def test_set_many_waits_and_retries_on_both_secondary_limit_messages(
    fake_github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    pauses: list[float] = []
    fake_github.on_graphql(
        "mutation",
        http_error(403, "You have exceeded a secondary rate limit."),
        {
            "errors": [
                {"message": "API rate limit exceeded for installation ID 1."},
            ]
        },
        {"data": {}},
    )
    fake_github.on(
        "GET", "/rate_limit", {"resources": {"graphql": {"reset": 0, "remaining": 9}}}
    )
    writes.set_many([("a", [{"fieldId": "f"}])], sleep=pauses.append)
    assert len(fake_github.graphql_variables("mutation")) == 3
    assert pauses == [60, 120, writes.PACE_SECONDS]


def test_set_many_does_not_pace_until_a_rate_limit_is_seen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api, "graphql", lambda _q, _v: {})
    pauses: list[float] = []
    writes.set_many(
        [(f"id{n}", [{"fieldId": "f"}]) for n in range(60)], sleep=pauses.append
    )
    assert pauses == []
