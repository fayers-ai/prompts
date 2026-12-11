"""Tests for gh-pr reports on a PR stuck past STUCK_SECONDS."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from test_github_pr import FakeGithub

from llm_prompts.watch.sources.github_pr import STUCK_SECONDS, GithubPrSource
from llm_prompts.watch.sources.rest import now

if TYPE_CHECKING:
    from conftest import FakeSubprocess

LONG_AGO = STUCK_SECONDS + 60


@pytest.fixture
def github(fake_subprocess: FakeSubprocess) -> FakeGithub:
    return FakeGithub(fake_subprocess)


@pytest.mark.parametrize(("started_at", "ci"), [(LONG_AGO, "stuck"), (0, "pending")])
def test_a_job_running_past_the_limit_is_stuck(
    github: FakeGithub, started_at: int, ci: str
) -> None:
    github.pr(
        [{"status": "in_progress", "conclusion": None, "started_at": now(started_at)}]
    )

    assert GithubPrSource("o/r", 7, None).poll()["ci"] == ci


def require(github: FakeGithub, *contexts: str) -> None:
    pull: Any = github.bodies["repos/o/r/pulls/7"]
    pull["base"] = {"ref": "main"}
    github.bodies["repos/o/r/rules/branches/main"] = [
        {
            "type": "required_status_checks",
            "parameters": {
                "required_status_checks": [{"context": c} for c in contexts]
            },
        }
    ]


@pytest.mark.parametrize(
    ("completed_at", "missing"), [(LONG_AGO, "true"), (0, "false")]
)
def test_a_required_check_missing_past_the_limit_is_reported(
    github: FakeGithub, completed_at: int, missing: str
) -> None:
    github.pr(
        [
            {
                "status": "completed",
                "conclusion": "success",
                "completed_at": now(completed_at),
            }
        ]
    )
    require(github, "check-0", "upgrade-smoke")

    fields = GithubPrSource("o/r", 7, None).poll()

    assert (fields["ci"], fields["missing_checks"]) == ("pending", missing)


@pytest.mark.parametrize(("date", "missing"), [(LONG_AGO, "true"), (0, "false")])
def test_a_required_check_on_a_commit_with_no_ci_past_the_limit_is_reported(
    github: FakeGithub, date: int, missing: str
) -> None:
    github.pr()
    require(github, "test")
    github.bodies["repos/o/r/commits/abc123"] = {
        "commit": {"committer": {"date": now(date)}}
    }

    fields = GithubPrSource("o/r", 7, None).poll()

    assert (fields["ci"], fields["missing_checks"]) == ("pending", missing)


@pytest.mark.parametrize(
    ("completed_at", "state", "unqueued"),
    [
        (LONG_AGO, "clean", "true"),
        (0, "clean", "false"),
        (LONG_AGO, "blocked", "false"),
    ],
)
def test_a_clean_auto_merge_pr_left_out_of_the_queue_past_the_limit_is_unqueued(
    github: FakeGithub, completed_at: int, state: str, unqueued: str
) -> None:
    github.pr(
        [
            {
                "status": "completed",
                "conclusion": "success",
                "completed_at": now(completed_at),
            }
        ]
    )
    pull: Any = github.bodies["repos/o/r/pulls/7"]
    pull.update(auto_merge={"merge_method": "squash"}, mergeable_state=state)

    assert GithubPrSource("o/r", 7, None).poll()["unqueued"] == unqueued


def test_the_failing_field_names_the_failed_runs_and_statuses(
    github: FakeGithub,
) -> None:
    github.pr(
        [
            {"name": "test", "status": "completed", "conclusion": "failure"},
            {"name": "lint", "status": "completed", "conclusion": "success"},
        ]
    )
    github.status(("pr-template-check", "failure"), ("local-review", "success"))

    assert GithubPrSource("o/r", 7, None).poll()["failing"] == "pr-template-check,test"
