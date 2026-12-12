"""Tests for gh-pr blocked while required review threads stay unresolved."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from test_github_pr import FakeGithub

from llm_prompts.watch.sources.github_pr import GithubPrSource

if TYPE_CHECKING:
    from conftest import FakeSubprocess

RULES = "repos/o/r/rules/branches/main"


def serve_threads(fake_subprocess: FakeSubprocess, *resolved: bool) -> None:
    nodes = [
        {"isResolved": done, "comments": {"nodes": [{"url": f"https://x/{i}"}]}}
        for i, done in enumerate(resolved)
    ]
    pull = {"baseRefName": "main", "reviewThreads": {"nodes": nodes}}
    fake_subprocess.on(
        "gh",
        "api",
        "graphql",
        stdout=json.dumps({"data": {"repository": {"pullRequest": pull}}}),
    )


@pytest.fixture
def github(fake_subprocess: FakeSubprocess) -> FakeGithub:
    github = FakeGithub(fake_subprocess)
    github.pr([{"name": "test", "status": "completed", "conclusion": "success"}])
    pull: Any = github.bodies["repos/o/r/pulls/7"]
    pull.update({"base": {"ref": "main"}, "review_comments": 0})
    github.bodies["repos/o/r/pulls/7/comments?per_page=100"] = []
    github.status(("pr-template-check", "success"), ("codeowner-review", "success"))
    github.bodies[RULES] = [
        {
            "type": "pull_request",
            "parameters": {"required_review_thread_resolution": True},
        }
    ]
    return github


def comment_on(github: FakeGithub) -> None:
    pull: Any = github.bodies["repos/o/r/pulls/7"]
    pull["review_comments"] = 1
    github.bodies["repos/o/r/pulls/7/comments?per_page=100"] = [
        {"id": 1, "body": "fix", "user": {"login": "reviewer"}}
    ]


@pytest.mark.parametrize(
    ("resolved", "blocked"),
    [((False,), "true"), ((True, False), "true"), ((True,), "false")],
)
def test_gh_pr_is_blocked_while_required_review_threads_are_unresolved(
    fake_subprocess: FakeSubprocess,
    github: FakeGithub,
    resolved: tuple[bool, ...],
    blocked: str,
) -> None:
    comment_on(github)
    serve_threads(fake_subprocess, *resolved)

    assert GithubPrSource("o/r", 7, None).poll()["blocked"] == blocked


def test_gh_pr_is_not_blocked_by_threads_the_rules_do_not_require_resolved(
    fake_subprocess: FakeSubprocess, github: FakeGithub
) -> None:
    comment_on(github)
    github.bodies[RULES] = []
    serve_threads(fake_subprocess, False)

    assert GithubPrSource("o/r", 7, None).poll()["blocked"] == "false"


def test_gh_pr_without_review_comments_reads_no_threads(
    fake_subprocess: FakeSubprocess, github: FakeGithub
) -> None:
    assert GithubPrSource("o/r", 7, None).poll()["blocked"] == "false"
    assert not [c for c in fake_subprocess.calls if "graphql" in c[0]]
