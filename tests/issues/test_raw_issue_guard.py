"""The shell guard that blocks raw issue creation for own repos."""

from __future__ import annotations

import pytest

from llm_prompts.guards.shell import gh_calls
from llm_prompts.issues.guard import raw_issue_block

GRAPHQL = (
    "gh api graphql -f query='mutation{createIssue(input:"
    '{repositoryId:R_kwDOabcdef12,title:"t"}){issue{id}}}\''
)
pytestmark = pytest.mark.usefixtures("scored")


@pytest.fixture
def scored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "llm_prompts.issues.guard.configured_list",
        lambda _name: ["github.com/mine/*"],
    )
    monkeypatch.setattr(gh_calls, "node_repo", lambda _id: "mine/prompts")


@pytest.mark.parametrize(
    "command",
    [
        "gh issue create -R mine/prompts --title t --body b",
        "gh api repos/mine/prompts/issues -f title=t",
        "gh api -X POST /repos/mine/prompts/issues --input body.json",
        GRAPHQL,
    ],
)
def test_blocks_raw_creation_for_a_scored_owner(command: str) -> None:
    block = raw_issue_block(command)
    assert block
    assert "fai-prompts issue create" in block


@pytest.mark.parametrize(
    "command",
    [
        "gh issue create -R other/prompts --title t --body b",
        "gh issue list -R mine/prompts",
        "gh issue comment 3 -R mine/prompts --body b",
        "gh api repos/mine/prompts/issues/3/comments -f body=b",
        "gh api repos/mine/prompts/issues",
        "fai-prompts issue create -R mine/prompts --title t --body-file - --no-flags",
    ],
)
def test_allows_other_calls(command: str) -> None:
    assert raw_issue_block(command) is None


def test_allows_everything_with_the_setting_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("llm_prompts.issues.guard.configured_list", lambda _n: [])
    assert raw_issue_block("gh issue create -R mine/prompts --title t") is None
