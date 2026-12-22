"""Tests for the batched GraphQL probe and its change gate."""

from __future__ import annotations

import copy
import subprocess

import pytest

from llm_prompts.watch.sources.gql import probe as probe_module
from llm_prompts.watch.sources.gql.probe import CHUNK, Probe


def node(number: int, **fields: object) -> dict[str, object]:
    return {"number": number, "state": "OPEN", "updatedAt": "t1", **fields}


class FakeGraphql:
    """Answers each aliased query from `nodes`, and records the queries."""

    def __init__(self) -> None:
        self.nodes: dict[int, dict[str, object]] = {}
        self.queries: list[str] = []
        self.failed: list[int] = []

    def __call__(self, query: str, variables: dict[str, object]) -> object:
        self.queries.append(query)
        data: dict[str, dict[str, object | None]] = {
            "repository": {
                f"n{n}": copy.deepcopy(self.nodes[n])
                for n in self.nodes
                if f"n{n}:" in query
            }
        }
        for n in self.failed:
            data["repository"][f"n{n}"] = None
        return data, [{"path": ["repository", f"n{n}"]} for n in self.failed]


@pytest.fixture
def graphql(monkeypatch: pytest.MonkeyPatch) -> FakeGraphql:
    fake = FakeGraphql()
    monkeypatch.setattr(probe_module, "graphql_partial", fake)
    return fake


def test_one_query_reads_every_watched_item_of_a_repo(graphql: FakeGraphql) -> None:
    graphql.nodes = {1: node(1), 2: node(2)}
    probe = Probe()
    probe.watch("o/r", 1)
    probe.watch("o/r", 2)
    assert probe.node("o/r", 1) == node(1)
    assert probe.node("o/r", 2) == node(2)
    assert len(graphql.queries) == 1


def test_a_repo_with_many_items_is_read_in_chunks(graphql: FakeGraphql) -> None:
    graphql.nodes = {n: node(n) for n in range(1, CHUNK + 6)}
    probe = Probe()
    for n in graphql.nodes:
        probe.watch("o/r", n)
    probe.node("o/r", 1)
    assert len(graphql.queries) == 2


def test_the_gate_opens_only_when_an_item_changed(graphql: FakeGraphql) -> None:
    graphql.nodes = {1: node(1), 2: node(2)}
    probe = Probe(max_age=0)
    probe.watch("o/r", 1)
    probe.watch("o/r", 2)
    assert probe.changed("o/r", 1)
    assert probe.changed("o/r", 2)
    assert not probe.changed("o/r", 1)
    graphql.nodes[2]["updatedAt"] = "t2"
    assert not probe.changed("o/r", 1)
    assert probe.changed("o/r", 2)


def test_a_failed_probe_leaves_the_gate_open(
    graphql: FakeGraphql, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe = Probe(max_age=0)
    probe.watch("o/r", 1)
    graphql.nodes = {1: node(1)}
    assert probe.changed("o/r", 1)

    def fail(_query: str, _variables: dict[str, object]) -> object:
        raise subprocess.CalledProcessError(1, ["POST"], stderr="down")

    monkeypatch.setattr(probe_module, "graphql_partial", fail)
    assert probe.node("o/r", 1) is None
    assert probe.changed("o/r", 1)


def test_unresolved_threads_come_from_the_node() -> None:
    def thread(done: bool, url: str) -> dict[str, object]:
        return {"isResolved": done, "comments": {"nodes": [{"url": url}]}}

    pull = node(
        1,
        baseRefName="main",
        reviewThreads={"nodes": [thread(True, "a"), thread(False, "b")]},
    )
    assert probe_module.open_thread_urls(pull) == ["b"]


def test_an_unchanged_pr_is_not_polled_in_full(
    graphql: FakeGraphql, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_prompts.watch.sources import github_pr

    graphql.nodes = {1: node(1)}
    monkeypatch.setattr(github_pr, "PROBE", Probe(max_age=0))
    polls: list[int] = []

    def poll(_self: object) -> dict[str, str]:
        polls.append(1)
        return {"ci": "none"}

    monkeypatch.setattr(github_pr.GithubPrSource, "_poll", poll)
    source = github_pr.GithubPrSource("o/r", 1, None)
    assert source.poll() == source.poll() == {"ci": "none"}
    assert len(polls) == 1
    graphql.nodes[1]["updatedAt"] = "t2"
    source.poll()
    assert len(polls) == 2


def test_an_error_on_one_alias_leaves_only_that_item_ungated(
    graphql: FakeGraphql,
) -> None:
    graphql.nodes = {1: node(1), 2: node(2)}
    probe = Probe(max_age=0)
    probe.watch("o/r", 1)
    probe.watch("o/r", 2)
    assert probe.changed("o/r", 1)
    assert probe.changed("o/r", 2)
    graphql.failed = [2]
    assert probe.node("o/r", 1) == node(1)
    assert not probe.changed("o/r", 1)
    assert probe.changed("o/r", 2)
    graphql.failed = []
    assert probe.changed("o/r", 2)


@pytest.mark.parametrize(
    "result",
    [{"ci": "pending"}, {"auto_merge": "true"}, {"idle": "true"}],
)
def test_a_time_dependent_result_is_not_gated(
    graphql: FakeGraphql, result: dict[str, str]
) -> None:
    graphql.nodes = {1: node(1)}
    probe = Probe(max_age=0)
    probe.watch("o/r", 1)
    polls: list[int] = []

    def poll() -> dict[str, str]:
        polls.append(1)
        return result

    probe.gated("o/r", 1, poll)
    probe.gated("o/r", 1, poll)
    assert len(polls) == 2


def test_a_stalled_result_is_still_gated(graphql: FakeGraphql) -> None:
    graphql.nodes = {1: node(1)}
    probe = Probe(max_age=0)
    probe.watch("o/r", 1)
    polls: list[int] = []

    def poll() -> dict[str, str]:
        polls.append(1)
        return {"stalled": "true"}

    probe.gated("o/r", 1, poll)
    probe.gated("o/r", 1, poll)
    assert len(polls) == 1


def test_sources_of_one_pr_with_different_variants_do_not_share_results(
    graphql: FakeGraphql,
) -> None:
    graphql.nodes = {1: node(1)}
    probe = Probe(max_age=0)
    probe.watch("o/r", 1)
    assert probe.gated("o/r", 1, lambda: "a", "head-a") == "a"
    assert probe.gated("o/r", 1, lambda: "b", "head-b") == "b"
    assert probe.gated("o/r", 1, lambda: "x", "head-a") == "a"
    assert probe.gated("o/r", 1, lambda: "x", "head-b") == "b"


def test_a_closed_pr_leaves_the_watched_set(graphql: FakeGraphql) -> None:
    graphql.nodes = {1: node(1, state="MERGED"), 2: node(2)}
    probe = Probe(max_age=0)
    probe.watch("o/r", 1)
    probe.watch("o/r", 2)
    probe.node("o/r", 1)
    graphql.queries.clear()
    probe.node("o/r", 2)
    assert "n1:" not in graphql.queries[0]
