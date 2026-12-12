"""Tests for gh-pr ci on a workflow that failed to start or a missing required check."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from test_github_pr import FakeGithub

from llm_prompts.watch.sources.github_pr import GithubPrSource
from llm_prompts.watch.sources.pr.reviews import open_threads, unresolved_threads

if TYPE_CHECKING:
    from conftest import FakeSubprocess

SUITES = "repos/o/r/commits/abc123/check-suites?per_page=100"
RULES = "repos/o/r/rules/branches/main"


@pytest.fixture
def github(fake_subprocess: FakeSubprocess) -> FakeGithub:
    github = FakeGithub(fake_subprocess)
    github.pr([{"name": "test", "status": "completed", "conclusion": "success"}])
    pull: Any = github.bodies["repos/o/r/pulls/7"]
    pull["base"] = {"ref": "main"}
    github.status(("pr-template-check", "success"), ("codeowner-review", "success"))
    return github


def serve_suite(github: FakeGithub, conclusion: str, path: str) -> None:
    """Serve one check suite whose workflow run at path ended with conclusion."""
    github.bodies[SUITES] = {
        "check_suites": [{"id": 5, "status": "completed", "conclusion": conclusion}]
    }
    github.bodies["repos/o/r/actions/runs?check_suite_id=5"] = {
        "workflow_runs": [{"id": 9, "path": path, "conclusion": conclusion}]
    }


def require(github: FakeGithub, *contexts: str) -> None:
    github.bodies[RULES] = [
        {
            "type": "required_status_checks",
            "parameters": {
                "required_status_checks": [{"context": c} for c in contexts]
            },
        }
    ]


def test_a_workflow_that_failed_to_start_fails_ci(github: FakeGithub) -> None:
    serve_suite(github, "startup_failure", ".github/workflows/ci.yml")

    assert GithubPrSource("o/r", 7, None).poll()["ci"] == "fail"


def test_a_missing_required_check_keeps_ci_pending(github: FakeGithub) -> None:
    require(github, "test", "pr-template-check", "upgrade-smoke")

    assert GithubPrSource("o/r", 7, None).poll()["ci"] == "pending"


@pytest.mark.parametrize(
    ("pull", "reviews", "rules", "required"),
    [
        ({}, [], [], "false"),
        ({"requested_reviewers": [{"login": "owner"}]}, [], [], "true"),
        ({"requested_reviewers": [{"login": "Copilot"}]}, [], [], "false"),
        ({}, [{"user": {"login": "owner"}, "state": "CHANGES_REQUESTED"}], [], "true"),
        (
            {},
            [],
            [
                {
                    "type": "pull_request",
                    "parameters": {"required_approving_review_count": 1},
                }
            ],
            "true",
        ),
        (
            {},
            [{"id": 1, "user": {"login": "owner"}, "state": "APPROVED"}],
            [
                {
                    "type": "pull_request",
                    "parameters": {"required_approving_review_count": 1},
                }
            ],
            "false",
        ),
    ],
)
def test_review_required_reads_github_review_state(
    github: FakeGithub,
    pull: dict[str, Any],
    reviews: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    required: str,
) -> None:
    body: Any = github.bodies["repos/o/r/pulls/7"]
    body.update(pull)
    github.bodies["repos/o/r/pulls/7/reviews?per_page=100"] = [
        {"id": 1, **review} for review in reviews
    ]
    github.bodies[RULES] = rules

    assert GithubPrSource("o/r", 7, None).poll()["review_required"] == required


THREADS = [
    {"isResolved": True, "comments": {"nodes": [{"url": "https://x/1"}]}},
    {"isResolved": False, "comments": {"nodes": [{"url": "https://x/2"}]}},
]


@pytest.mark.parametrize(
    ("required", "unresolved"), [(True, ["https://x/2"]), (False, [])]
)
def test_unresolved_threads_lists_open_threads_where_rules_require_resolution(
    fake_subprocess: FakeSubprocess, required: bool, unresolved: list[str]
) -> None:
    pull = {"baseRefName": "main", "reviewThreads": {"nodes": THREADS}}
    fake_subprocess.on(
        "gh",
        "api",
        "graphql",
        stdout=json.dumps({"data": {"repository": {"pullRequest": pull}}}),
    )
    fake_subprocess.on(
        "gh",
        "api",
        RULES,
        stdout=json.dumps(
            [
                {
                    "type": "pull_request",
                    "parameters": {"required_review_thread_resolution": required},
                }
            ]
        ),
    )

    assert unresolved_threads("o/r", 7) == unresolved


def test_open_threads_reads_a_pr_once_within_the_cache_window(
    fake_subprocess: FakeSubprocess,
) -> None:
    pull = {"baseRefName": "main", "reviewThreads": {"nodes": THREADS}}
    fake_subprocess.on(
        "gh",
        "api",
        "graphql",
        stdout=json.dumps({"data": {"repository": {"pullRequest": pull}}}),
    )
    assert open_threads("o/r", 7) == open_threads("o/r", 7)
    assert open_threads("o/r", 8)
    assert len(fake_subprocess.calls) == 2
