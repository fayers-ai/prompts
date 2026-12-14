"""Tests for the watch gh-triage source."""

from __future__ import annotations

import json
import re
import subprocess
import time
from typing import Any, TYPE_CHECKING

import pytest
from conftest import FakeSubprocess

from llm_prompts.watch.core.runner import watch
from llm_prompts.watch.sources.github_triage import MAX_AGE, GithubTriageSource

if TYPE_CHECKING:
    from llm_prompts.watch.core.source import Fields

VIEWER = "me"
LAST_PAGE = {"hasNextPage": False}
ISSUE_PAGE = 2


def pull_request(
    number: int,
    *,
    draft: bool = False,
    unresolved: bool = False,
    reviewer: str = "x",
    author: str = "x",
) -> dict[str, Any]:
    return {
        "number": number,
        "author": {"login": author},
        "url": f"https://github.com/o/r/pull/{number}",
        "title": f"title {number}",
        "isDraft": draft,
        "reviewThreads": {
            "pageInfo": LAST_PAGE,
            "nodes": [{"isResolved": not unresolved}],
        },
        "reviews": {
            "pageInfo": LAST_PAGE,
            "nodes": [
                {"author": {"login": reviewer}, "state": "COMMENTED", "body": "ok"}
            ],
        },
    }


class FakeGithub:
    """Serves the open-PR list over REST with an ETag, and the triage queries over GraphQL."""

    def __init__(self, fake_subprocess: FakeSubprocess) -> None:
        self.nodes: list[dict[str, Any]] = []
        self.thread_authors: dict[int, list[str]] = {}
        self.version = 0
        self.upcoming: list[list[dict[str, Any]]] = []
        self.queries: list[str] = []
        self.issues: list[dict[str, Any]] = []
        self.issues_version = 0
        fake_subprocess.on_match(
            lambda argv: argv[:3] == ["gh", "api", "-i"], side_effect=self._rest
        )
        fake_subprocess.on_match(
            lambda argv: argv[:3] == ["gh", "api", "graphql"],
            side_effect=self._graphql,
        )

    def change(self, *nodes: dict[str, Any]) -> None:
        self.nodes = list(nodes)
        self.version += 1

    def _rest(
        self, argv: list[str], kwargs: dict[str, Any]
    ) -> subprocess.CompletedProcess[str]:
        if argv[3].startswith("repos/o/r/issues?state=open&per_page=100"):
            return self._issues_response(argv, int(argv[3].partition("&page=")[2] or 1))
        assert argv[3] == "repos/o/r/pulls?state=open&per_page=100"
        if self.upcoming:
            self.change(*self.upcoming.pop(0))
        etag = f'"{self.version}"'
        if f"If-None-Match: {etag}" in argv:
            return subprocess.CompletedProcess(
                argv, 1, f"HTTP/2.0 304 Not Modified\nEtag: {etag}\n\n", "gh: HTTP 304"
            )
        return subprocess.CompletedProcess(
            argv, 0, f"HTTP/2.0 200 OK\nEtag: {etag}\n\n[]", ""
        )

    def open_issues(self, *numbers: int, pulls: tuple[int, ...] = ()) -> None:
        self.issues = [{"number": n, "pull_request": {}} for n in pulls] + [
            {"number": n} for n in numbers
        ]
        self.issues_version += 1

    def _issues_response(
        self, argv: list[str], page: int
    ) -> subprocess.CompletedProcess[str]:
        etag = f'"i{self.issues_version}"'
        if f"If-None-Match: {etag}" in argv:
            return subprocess.CompletedProcess(
                argv, 1, f"HTTP/2.0 304 Not Modified\nEtag: {etag}\n\n", "gh: HTTP 304"
            )
        items = self.issues[(page - 1) * ISSUE_PAGE : page * ISSUE_PAGE]
        link = (
            f'Link: <repos/o/r/issues?state=open&per_page=100&page={page + 1}>; rel="next"\n'
            if page * ISSUE_PAGE < len(self.issues)
            else ""
        )
        return subprocess.CompletedProcess(
            argv,
            0,
            f"HTTP/2.0 200 OK\nEtag: {etag}\n{link}\n{json.dumps(items)}",
            "",
        )

    def _graphql(
        self, argv: list[str], kwargs: dict[str, Any]
    ) -> subprocess.CompletedProcess[str]:
        query = next(arg for arg in argv if arg.startswith("query="))
        self.queries.append(query)
        if "comments(first: 1)" in query:
            repository = {
                f"pr{number}": {
                    "reviewThreads": {
                        "nodes": [
                            {
                                "comments": {
                                    "nodes": [{"author": {"login": a}, "body": "b"}]
                                }
                            }
                            for a in self.thread_authors.get(number, [])
                        ]
                    }
                }
                for number in map(int, re.findall(r"pr(\d+):", query))
            }
            data: dict[str, Any] = {"repository": repository}
        else:
            data = {
                "viewer": {"login": VIEWER},
                "repository": {
                    "pullRequests": {"pageInfo": LAST_PAGE, "nodes": self.nodes}
                },
            }
        return subprocess.CompletedProcess(argv, 0, json.dumps({"data": data}), "")


@pytest.fixture
def github(fake_subprocess: FakeSubprocess, isolated_home: object) -> FakeGithub:
    return FakeGithub(fake_subprocess)


def test_gh_triage_prints_the_full_list_when_a_ready_pr_appears(
    github: FakeGithub, capsys: pytest.CaptureFixture[str]
) -> None:
    ready = pull_request(1, reviewer=VIEWER)
    hidden = [pull_request(2, draft=True), pull_request(3, unresolved=True)]
    github.upcoming = [[ready, *hidden], [pull_request(4), ready, *hidden]]

    assert (
        watch([GithubTriageSource("o/r")], ["changed:list"], interval=0, timeout=5) == 0
    )
    assert capsys.readouterr().out == (
        "gh-triage o/r: changed:list\n"
        "**o/r**\n"
        "- \u2705 addressed: [#1](https://github.com/o/r/pull/1) title 1\n"
        "- \U0001f440 to review: [#4](https://github.com/o/r/pull/4) title 4\n"
    )


def test_gh_triage_others_only_leaves_out_the_viewers_own_prs(
    github: FakeGithub, capsys: pytest.CaptureFixture[str]
) -> None:
    mine = pull_request(1, author=VIEWER)
    github.upcoming = [[mine], [mine, pull_request(2)]]

    assert (
        watch(
            [GithubTriageSource("o/r", others_only=True)],
            ["changed:list"],
            interval=0,
            timeout=5,
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "#2" in out
    assert "#1" not in out


def test_gh_triage_marks_a_pr_addressed_when_the_viewer_opened_a_thread(
    github: FakeGithub,
) -> None:
    github.change(pull_request(1), pull_request(2))
    github.thread_authors = {1: [VIEWER], 2: ["x"]}

    assert GithubTriageSource("o/r").poll()["list"] == (
        "**o/r**\n"
        "- \u2705 addressed: [#1](https://github.com/o/r/pull/1) title 1\n"
        "- \U0001f440 to review: [#2](https://github.com/o/r/pull/2) title 2"
    )


def test_gh_triage_reads_thread_comments_only_for_ready_prs_the_viewer_has_not_reviewed(
    github: FakeGithub,
) -> None:
    github.change(
        pull_request(1, reviewer=VIEWER),
        pull_request(2),
        pull_request(3, unresolved=True),
        pull_request(4, draft=True),
    )

    GithubTriageSource("o/r").poll()

    (_, comments) = github.queries
    assert re.findall(r"pr(\d+):", comments) == ["2"]


def test_gh_triage_skips_graphql_while_the_pr_list_is_unchanged(
    github: FakeGithub,
) -> None:
    github.change(pull_request(1))
    source = GithubTriageSource("o/r")
    first = source.poll()
    github.queries.clear()

    assert source.poll() == first
    assert github.queries == []


def test_gh_triage_queries_again_when_the_pr_list_changes(github: FakeGithub) -> None:
    github.change(pull_request(1))
    source = GithubTriageSource("o/r")
    source.poll()

    github.change(pull_request(1), pull_request(2))

    assert source.poll()["count"] == "2"


def test_gh_triage_queries_again_when_the_last_result_is_old(
    github: FakeGithub, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.change(pull_request(1))
    source = GithubTriageSource("o/r")
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    source.poll()
    github.queries.clear()

    monkeypatch.setattr(time, "time", lambda: now + MAX_AGE)
    source.poll()

    assert github.queries


def test_gh_triage_a_later_watch_reuses_the_result_an_earlier_one_stored(
    github: FakeGithub,
) -> None:
    github.change(pull_request(1))
    watch([GithubTriageSource("o/r")], ["count=1"], interval=0, timeout=5)
    github.queries.clear()

    watch([GithubTriageSource("o/r")], ["count=1"], interval=0, timeout=5)

    assert github.queries == []


def test_gh_triage_fails_cleanly_when_the_default_repository_lookup_fails(
    fake_subprocess: FakeSubprocess, isolated_home: object
) -> None:
    fake_subprocess.on("gh", "repo", "view", returncode=1, stderr="not a repository")

    assert watch([GithubTriageSource("")], ["update"], interval=0, timeout=5) == 1


def test_gh_triage_issue_names_the_opened_issue_and_ignores_pr_changes(
    github: FakeGithub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.open_issues(4, pulls=(9,))
    source = GithubTriageSource("o/r")
    original = source.poll
    calls = 0

    def poll() -> Fields:
        nonlocal calls
        calls += 1
        if calls == 2:
            github.change(pull_request(1), pull_request(2))
            github.open_issues(4, pulls=(9, 10))
        if calls == 3:
            github.open_issues(4, 7, pulls=(9, 10))
        return original()

    source.poll = poll  # type: ignore[method-assign]
    assert watch([source], ["issue"], interval=0, timeout=5) == 0
    assert capsys.readouterr().out == (
        "gh-triage o/r: issue (issue_changes=opened=7)\n"
    )


def test_gh_triage_issue_reports_opened_and_closed_numbers_in_json(
    github: FakeGithub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.open_issues(4, 5)
    source = GithubTriageSource("o/r")
    original = source.poll
    calls = 0

    def poll() -> Fields:
        nonlocal calls
        calls += 1
        if calls == 2:
            github.open_issues(5, 7)
        return original()

    source.poll = poll  # type: ignore[method-assign]
    watch([source], ["issue"], interval=0, timeout=5, as_json=True)

    fields = json.loads(capsys.readouterr().out)["fields"]
    assert (fields["issue_changes"], fields["opened"], fields["closed"]) == (
        "opened=7 closed=4",
        "7",
        "4",
    )


def test_gh_triage_issues_are_not_crowded_out_by_pull_requests(
    github: FakeGithub,
) -> None:
    github.open_issues(4, 5, 6, pulls=(7, 8, 9))

    assert GithubTriageSource("o/r").poll()["issues"] == "4,5,6"


def test_gh_triage_reads_a_last_page_again_so_a_new_page_is_found(
    github: FakeGithub,
) -> None:
    github.open_issues(4, 5)
    source = GithubTriageSource("o/r")
    source.poll()

    github.issues.append({"number": 6})

    assert source.poll()["issues"] == "4,5,6"


def test_gh_triage_issues_field_is_none_without_issues(github: FakeGithub) -> None:
    assert GithubTriageSource("o/r").poll()["issues"] == "none"
