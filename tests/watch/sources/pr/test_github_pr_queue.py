"""Tests for the watch gh-pr source's queue_failed and idle fields."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from test_github_pr import FakeGithub, queue_entry
from test_github_pr_dequeued import MergeOnEventsRead

from llm_prompts.watch.sources.github_pr import GithubPrSource
from llm_prompts.watch.sources.rest import now

if TYPE_CHECKING:
    from conftest import FakeSubprocess

RUNS = "repos/o/r/actions/runs?event=merge_group&per_page=100"
ADDED = {"event": "added_to_merge_queue", "created_at": "2000-01-01T00:00:00Z"}
DAY = 86400


def run(
    conclusion: str,
    pr: int = 7,
    created: str = "2026-01-01T00:00:00Z",
    name: str = "ci",
) -> dict[str, str]:
    return {
        "name": name,
        "head_branch": f"gh-readonly-queue/main/pr-{pr}-abcdef",
        "conclusion": conclusion,
        "created_at": created,
    }


@pytest.fixture
def github(fake_subprocess: FakeSubprocess) -> FakeGithub:
    queue_entry(fake_subprocess, None)
    github = FakeGithub(fake_subprocess)
    github.pr([{"status": "completed", "conclusion": "success"}])
    return github


def queue(github: FakeGithub, *runs: dict[str, str], queued: bool = True) -> None:
    events: Any = github.bodies["repos/o/r/issues/7/events?per_page=100"]
    if queued:
        events.append(ADDED)
    github.bodies[RUNS] = {"workflow_runs": list(runs)}


@pytest.mark.parametrize(
    ("runs", "queued", "queue_failed"),
    [
        ([run("failure")], True, "true"),
        ([run("success")], True, "false"),
        ([run("failure", pr=8)], True, "false"),
        (
            [run("failure"), run("success", created="2026-01-02T00:00:00Z")],
            True,
            "false",
        ),
        ([run("failure"), run("success", name="other")], True, "true"),
        ([run("failure")], False, "false"),
    ],
)
def test_queue_failed_is_true_for_a_queued_pr_whose_latest_merge_group_run_failed(
    github: FakeGithub, runs: list[dict[str, str]], queued: bool, queue_failed: str
) -> None:
    queue(github, *runs, queued=queued)

    assert GithubPrSource("o/r", 7, None).poll()["queue_failed"] == queue_failed


@pytest.mark.parametrize(
    ("entry", "queue_failed"),
    [
        ({"id": "q", "state": "AWAITING_CHECKS"}, "false"),
        ({"id": "q", "state": "QUEUED"}, "false"),
        ({"id": "q", "state": "MERGEABLE"}, "false"),
        ({"id": "q", "state": "LOCKED"}, "false"),
        ({"id": "q", "state": "UNMERGEABLE"}, "true"),
        (None, "true"),
    ],
)
def test_queue_failed_depends_on_the_merge_queue_entry_state(
    github: FakeGithub,
    fake_subprocess: FakeSubprocess,
    entry: dict[str, str] | None,
    queue_failed: str,
) -> None:
    queue(github, run("failure"))
    queue_entry(fake_subprocess, entry)

    assert GithubPrSource("o/r", 7, None).poll()["queue_failed"] == queue_failed


def test_queue_failed_is_false_when_the_pr_merged_after_the_events_read(
    github: FakeGithub,
) -> None:
    queue(github, run("failure"))
    github.bodies = MergeOnEventsRead(github.bodies)  # type: ignore[assignment]

    assert GithubPrSource("o/r", 7, None).poll()["queue_failed"] == "false"


def test_queue_failed_ignores_runs_that_ended_before_the_latest_enqueue(
    github: FakeGithub,
) -> None:
    queue(github, run("failure", created="2026-01-01T00:00:00Z"))
    events: Any = github.bodies["repos/o/r/issues/7/events?per_page=100"]
    events[-1] = {**ADDED, "created_at": "2026-01-02T00:00:00Z"}

    assert GithubPrSource("o/r", 7, None).poll()["queue_failed"] == "false"


@pytest.mark.parametrize(
    ("state", "idle"),
    [
        ((2 * DAY, True, False, False), "true"),
        ((2 * DAY, False, True, False), "true"),
        ((0, True, False, False), "false"),
        ((2 * DAY, False, False, False), "false"),
        ((2 * DAY, True, False, True), "false"),
    ],
)
def test_idle_is_true_for_a_queued_or_auto_merge_pr_with_no_activity_for_a_day(
    github: FakeGithub, state: tuple[int, bool, bool, bool], idle: str
) -> None:
    updated, queued, auto_merge, draft = state
    github.pr(
        [
            {
                "status": "completed",
                "conclusion": "success",
                "completed_at": now(updated),
            }
        ],
        updated_at=now(updated),
    )
    pull: Any = github.bodies["repos/o/r/pulls/7"]
    pull.update(
        draft=draft, auto_merge={"merge_method": "squash"} if auto_merge else None
    )
    if queued:
        queue(github)
    else:
        github.bodies["repos/o/r/issues/7/events?per_page=100"] = []

    assert GithubPrSource("o/r", 7, None).poll()["idle"] == idle
