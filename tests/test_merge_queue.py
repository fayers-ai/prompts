"""Tests that a PR in the merge queue counts as auto-merge on, as GitHub clears its autoMergeRequest there."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from conftest import ContributeRemote, FakeGitHub, FakeSubprocess

from llm_prompts import contribute, github_api


def _queue(*numbers: int) -> dict[str, Any]:
    nodes = [{"number": number, "mergeQueueEntry": {"id": "q"}} for number in numbers]
    nodes.append({"number": 9, "mergeQueueEntry": None})
    return {"data": {"search": {"pageInfo": {"hasNextPage": False}, "nodes": nodes}}}


def test_update_leaves_a_queued_pr_to_the_queue(
    contribute_remote: ContributeRemote, tmp_path: Path
) -> None:
    contribute_remote.main()
    for number in (3, 4):
        contribute_remote.unmanaged_pr(f"someone/{number}", number, [])
        contribute_remote.head(number, f"s{number}")

    def behind(argv: list[str], kwargs: dict[str, Any]) -> None:
        raise subprocess.CalledProcessError(1, argv, stderr="")

    contribute_remote.fake.on("merge-base", "--is-ancestor", side_effect=behind)
    contribute_remote.fake.on("gh", "api", "graphql", stdout=json.dumps(_queue(3)))

    contribute.run_update(tmp_path, True)

    updates = contribute_remote.fake.matching("gh", "pr", "update-branch")
    assert [argv[3] for argv in updates] == ["4"]


def test_queued_numbers_through_the_api(
    fake_subprocess: FakeSubprocess, fake_github: FakeGitHub, tmp_path: Path
) -> None:
    fake_subprocess.on("remote", "get-url", "upstream", returncode=2)
    fake_subprocess.on(
        "remote", "get-url", "origin", stdout="git@github.com:octo/widgets.git\n"
    )
    fake_github.on("GET", "/repos/octo/widgets", {"full_name": "octo/widgets"})
    fake_github.on_graphql("viewer { login", {"data": {"viewer": {"login": "octo"}}})
    fake_github.on_graphql("mergeQueueEntry { id }", _queue(5))

    assert github_api.queued_numbers(tmp_path, None) == {5}


def test_queue_search_failure_warns_and_returns_none(
    fake_subprocess: FakeSubprocess, tmp_path: Path, capsys: Any
) -> None:
    fake_subprocess.on("gh", "api", "graphql", stdout="not json")

    assert github_api.queued_numbers(tmp_path, "octo/widgets") == frozenset()
    assert "merge queue search failed" in capsys.readouterr().err


def test_queued_numbers_pages_through_gh(
    fake_subprocess: FakeSubprocess, tmp_path: Path
) -> None:
    first = {
        "pageInfo": {"hasNextPage": True, "endCursor": "c1"},
        "nodes": [{"number": 1, "mergeQueueEntry": {"id": "q"}}],
    }
    pages = [json.dumps({"data": {"search": first}}), json.dumps(_queue(2))]
    fake_subprocess.on("gh", "api", "graphql", stdout=pages)

    assert github_api.queued_numbers(tmp_path, "octo/widgets") == {1, 2}


def test_queue_search_gh_error_warns_and_returns_none(
    fake_subprocess: FakeSubprocess, tmp_path: Path, capsys: Any
) -> None:
    fake_subprocess.on("gh", "api", "graphql", returncode=1, stderr="boom")

    assert github_api.queued_numbers(tmp_path, "octo/widgets") == frozenset()
    assert "merge queue search failed" in capsys.readouterr().err


def test_queue_search_null_data_warns_and_returns_none(
    fake_subprocess: FakeSubprocess, tmp_path: Path, capsys: Any
) -> None:
    body = {"data": None, "errors": [{"message": "bad"}]}
    fake_subprocess.on("gh", "api", "graphql", stdout=json.dumps(body))

    assert github_api.queued_numbers(tmp_path, "octo/widgets") == frozenset()
    assert "merge queue search failed" in capsys.readouterr().err


def test_queue_search_token_error_warns_and_returns_none(
    fake_subprocess: FakeSubprocess,
    fake_github: FakeGitHub,
    tmp_path: Path,
    capsys: Any,
) -> None:
    fake_subprocess.on("remote", "get-url", "upstream", returncode=2)
    fake_subprocess.on(
        "remote", "get-url", "origin", stdout="git@github.com:octo/widgets.git\n"
    )
    fake_github.on("GET", "/repos/octo/widgets", {"full_name": "octo/widgets"})
    fake_github.on_graphql("viewer { login", {"data": {"viewer": {"login": "octo"}}})
    fake_github.on_graphql("mergeQueueEntry { id }", {"errors": [{"message": "bad"}]})

    assert github_api.queued_numbers(tmp_path, None) == frozenset()
    assert "merge queue search failed" in capsys.readouterr().err
