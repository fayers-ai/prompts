"""Tests for gh-pr ci on a workflow that failed to start or a missing required check."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from test_github_pr import FakeGithub

from llm_prompts.watch.sources.github_pr import GithubPrSource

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
