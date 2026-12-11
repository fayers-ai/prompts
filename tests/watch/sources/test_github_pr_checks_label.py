"""Tests for gh-pr and ready with a possibly stale blocked:checks label."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from test_github_pr import FakeGithub

from llm_prompts.github import contribute
from llm_prompts.watch.core.runner import watch
from llm_prompts.watch.sources.github_pr import GithubPrSource

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import FakeSubprocess

PASSED = [{"status": "completed", "conclusion": "success"}]


pytestmark = pytest.mark.usefixtures("no_open_threads")


@pytest.fixture
def no_open_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(contribute, "thread_blockers", lambda _slug, _number: [])


@pytest.fixture
def github(fake_subprocess: FakeSubprocess) -> FakeGithub:
    return FakeGithub(fake_subprocess)


def test_checks_label_with_dependencies_and_a_pending_unblocked_status(
    github: FakeGithub,
) -> None:
    github.pr(PASSED, labels=("blocked:dependencies", "blocked:checks"))
    github.status(("unblocked", "pending"))

    fields = GithubPrSource("o/r", 7, None).poll()

    assert [fields[k] for k in ("ci", "blocked", "merge_blocked")] == [
        "pass",
        "true",
        "false",
    ]


def test_merge_blocked_stops_once_ci_passes_while_blocked_stays_true(
    github: FakeGithub,
) -> None:
    github.pr(PASSED, labels=("blocked:checks",))

    stops = [
        watch([GithubPrSource("o/r", 7, None)], [until], interval=0, timeout=0.05)
        for until in ("blocked", "merge_blocked")
    ]

    assert stops == [0, 124]


def test_ready_accepts_a_stale_checks_label_once_ci_passes(
    github: FakeGithub, fake_subprocess: FakeSubprocess, tmp_path: Path
) -> None:
    github.pr(PASSED, labels=("blocked:checks",))
    fake_subprocess.on("remote", "get-url", "upstream", returncode=2)
    fake_subprocess.on("remote", "get-url", "origin", stdout="git@github.com:o/r.git\n")
    fake_subprocess.on(
        "gh", "api", "repos/o/r/contents/.github/pr-body.json", stdout="{}"
    )
    fake_subprocess.on("gh", "api", "repos/o/r/labels", stdout="review:agent\n")
    fake_subprocess.on("gh", "api", "graphql", returncode=1)

    assert contribute.run_ready(tmp_path, 7, "agent") == 0


def test_ready_with_a_new_tier_dequeues_a_queued_pr_before_relabeling(
    github: FakeGithub, fake_subprocess: FakeSubprocess, tmp_path: Path
) -> None:
    github.pr(PASSED, labels=("review:agent",), queue=("added_to_merge_queue",))
    fake_subprocess.on("remote", "get-url", "upstream", returncode=2)
    fake_subprocess.on("remote", "get-url", "origin", stdout="git@github.com:o/r.git\n")
    fake_subprocess.on(
        "gh", "api", "repos/o/r/contents/.github/pr-body.json", stdout="{}"
    )
    fake_subprocess.on(
        "gh", "api", "repos/o/r/labels", stdout="review:agent\nreview:human\n"
    )
    pull = {"id": "PR_7", "isInMergeQueue": True}
    fake_subprocess.on(
        "gh",
        "api",
        "graphql",
        stdout=[
            json.dumps({"data": {"repository": {"pullRequest": pull}}}),
            '{"data": {}}',
            json.dumps(
                {
                    "data": {
                        "repository": {
                            "pullRequest": {
                                **pull,
                                "merged": False,
                                "autoMergeRequest": None,
                            }
                        }
                    }
                }
            ),
        ],
    )

    assert contribute.run_ready(tmp_path, 7, "human") == 0
    commands = [" ".join(argv) for argv in fake_subprocess.commands]
    dequeue = next(i for i, c in enumerate(commands) if "dequeuePullRequest" in c)
    assert "id=PR_7" in commands[dequeue]
    assert dequeue < next(
        i for i, c in enumerate(commands) if c.startswith("gh pr edit")
    )
