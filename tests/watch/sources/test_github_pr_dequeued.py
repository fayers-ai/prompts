"""Tests for the watch gh-pr source's dequeued field."""

from __future__ import annotations

from collections import UserDict
import json

from conftest import FakeSubprocess, run_cli, watch_timeout
import pytest
from test_github_pr import FakeGithub

OLD = "2000-01-01T00:00:00Z"
NEW = "2999-01-01T00:00:00Z"
ADDED = {"event": "added_to_merge_queue", "created_at": OLD}
REMOVED = {"event": "removed_from_merge_queue", "created_at": NEW}


class MergeOnEventsRead(UserDict[str, object]):
    """Bodies whose pull request reads as merged once the issue events were read."""

    def __getitem__(self, path: str) -> object:
        if path.endswith("/events?per_page=100"):
            self.data["repos/o/r/pulls/7"]["merged"] = True  # type: ignore[index]
        return super().__getitem__(path)


def queue_entry(fake_subprocess: FakeSubprocess, entry: object) -> None:
    pull = {"mergeQueueEntry": entry}
    fake_subprocess.on(
        "gh",
        "api",
        "graphql",
        stdout=json.dumps({"data": {"repository": {"pullRequest": pull}}}),
    )


@pytest.fixture
def github(fake_subprocess: FakeSubprocess) -> FakeGithub:
    queue_entry(fake_subprocess, None)
    return FakeGithub(fake_subprocess)


@pytest.mark.parametrize(
    ("pull", "events", "dequeued"),
    [
        ({}, [ADDED], False),
        ({}, [ADDED, {**REMOVED, "created_at": OLD}], False),
        ({}, [ADDED, REMOVED], True),
        ({}, [ADDED, REMOVED, {**ADDED, "created_at": NEW}], False),
        ({"draft": True}, [ADDED, REMOVED], False),
        ({"auto_merge": {"merge_method": "squash"}}, [ADDED, REMOVED], False),
        ({"merged": True}, [ADDED, REMOVED], False),
    ],
    ids=[
        "queued",
        "dequeued before the watch",
        "dequeued",
        "requeued after the removal",
        "draft",
        "auto-merge on",
        "merged before the events read",
    ],
)
def test_gh_pr_reports_dequeued_for_a_removal_after_the_watch_started(
    github: FakeGithub,
    monkeypatch: pytest.MonkeyPatch,
    pull: dict[str, object],
    events: list[dict[str, str]],
    dequeued: bool,
) -> None:
    github.pr([{"status": "completed", "conclusion": "success"}])
    merged = bool(pull.get("merged"))
    if merged:
        github.bodies = MergeOnEventsRead(github.bodies)  # type: ignore[assignment]
        pull = {}
    github.bodies["repos/o/r/pulls/7"].update(pull)  # type: ignore[attr-defined]
    github.bodies["repos/o/r/issues/7/events?per_page=100"] = events

    expected = 0 if dequeued else 1 if merged else 124
    timeout = str(watch_timeout(expect_timeout=expected == 124))
    argv = ("7", "--repo", "o/r", "--until", "dequeued", "--json", "--timeout", timeout)

    assert run_cli(monkeypatch, "gh-pr", *argv) == expected


def test_gh_pr_does_not_report_dequeued_while_the_merge_queue_holds_the_pr(
    github: FakeGithub,
    fake_subprocess: FakeSubprocess,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    github.pr([{"status": "completed", "conclusion": "success"}])
    github.bodies["repos/o/r/issues/7/events?per_page=100"] = [ADDED, REMOVED]
    queue_entry(fake_subprocess, {"id": "MQE_1"})
    argv = ("7", "--repo", "o/r", "--until", "dequeued", "--json", "--timeout")

    code = run_cli(monkeypatch, "gh-pr", *argv, str(watch_timeout(expect_timeout=True)))

    assert code == 124


def test_gh_pr_since_reports_a_removal_after_that_time(
    github: FakeGithub, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.pr([{"status": "completed", "conclusion": "success"}])
    github.bodies["repos/o/r/issues/7/events?per_page=100"] = [
        ADDED,
        {**REMOVED, "created_at": "2000-06-01T00:00:00Z"},
    ]

    timeout = str(watch_timeout(expect_timeout=False))
    argv = ("7", "--repo", "o/r", "--until", "dequeued", "--timeout", timeout)

    assert run_cli(monkeypatch, "gh-pr", *argv, "--since", "2000-02-01T00:00:00Z") == 0
