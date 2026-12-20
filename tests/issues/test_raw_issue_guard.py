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
        lambda _name: ["github.com/fayers-ai/*", "github.com/mine/*"],
    )
    monkeypatch.setattr(gh_calls, "node_repo", lambda _id: "fayers-ai/prompts")


@pytest.mark.parametrize(
    "command",
    [
        "gh issue create -R fayers-ai/prompts --title t --body b",
        "gh api repos/fayers-ai/prompts/issues -f title=t",
        "gh api -X POST /repos/fayers-ai/prompts/issues --input body.json",
        "gh issue create -R github.com/fayers-ai/prompts --title t --body b",
        "gh issue create -R https://github.com/fayers-ai/prompts.git --title t",
        "gh issue create -R fayers-ai/Prompts --title t --body b",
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
        "gh issue create -R mine/app --title t --body b",
        "gh issue list -R fayers-ai/prompts",
        "gh issue comment 3 -R fayers-ai/prompts --body b",
        "gh api repos/fayers-ai/prompts/issues/3/comments -f body=b",
        "gh api repos/fayers-ai/prompts/issues",
        "fai-prompts issue create -R fayers-ai/prompts --title t --body-file -",
    ],
)
def test_allows_other_calls(command: str) -> None:
    assert raw_issue_block(command) is None


def test_allows_everything_with_the_setting_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("llm_prompts.issues.guard.configured_list", lambda _n: [])
    assert raw_issue_block("gh issue create -R fayers-ai/prompts --title t") is None
