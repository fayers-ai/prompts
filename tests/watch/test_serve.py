"""Tests for the watch serve loop."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, ClassVar

import pytest

from llm_prompts.watch.core import serve
from llm_prompts.watch.core.source import WatchError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


class Stub:
    default_interval = 0.0
    aliases: ClassVar[dict[str, list[str]]] = {}

    def __init__(self, label: str, *states: str) -> None:
        self.label, self.states = label, iter(states)

    def describe(self) -> str:
        return self.label

    def poll(self) -> dict[str, str]:
        return {"state": next(self.states)}


def _build(
    stubs: dict[str, Stub],
) -> Callable[[str, object], tuple[list[Stub], list[str]]]:
    def build(source: str, args: object) -> tuple[list[Stub], list[str]]:
        assert source == "pr"
        return [stubs[str(args)]], ["changed:state"]

    return build


def _add(ident: str) -> str:
    return json.dumps({"op": "add", "id": ident, "source": "pr", "args": ident})


def _run(
    lines: list[str], stubs: dict[str, Stub], rounds: int
) -> list[dict[str, object]]:
    out: list[str] = []
    feed: Iterator[list[str] | None] = iter([lines] + [[]] * (rounds - 1))
    serve.serve(
        lambda _wait: next(feed, None),
        _build(stubs),
        out.append,
        interval=0,
    )
    return [json.loads(line) for line in out]


def test_events_are_tagged_with_the_id() -> None:
    stubs = {"a": Stub("pr a", "x", "y"), "b": Stub("pr b", "x", "x")}
    events = _run([_add("a"), _add("b")], stubs, 2)

    assert [e["id"] for e in events] == ["a"]
    assert events[0]["fields"] == {"state": "y"}


def test_remove_stops_polling() -> None:
    stubs = {"a": Stub("pr a", "x", "y")}
    add = json.dumps({"op": "add", "id": "a", "source": "pr", "args": "a"})
    out: list[str] = []
    feed = iter([[add], [json.dumps({"op": "remove", "id": "a"})], []])
    serve.serve(lambda _wait: next(feed, None), _build(stubs), out.append, interval=0)

    assert out == []


def test_a_bad_line_reports_an_error_event() -> None:
    events = _run(["not json"], {}, 1)

    assert events[0]["error"]


def test_a_failed_build_reports_an_error_for_the_id() -> None:
    def build(_: str, __: object) -> tuple[list[Stub], list[str]]:
        raise WatchError("nope")

    out: list[str] = []
    line = json.dumps({"op": "add", "id": "z", "source": "pr", "args": []})
    feed = iter([[line]])
    serve.serve(lambda _wait: next(feed, None), build, out.append, interval=0)

    assert json.loads(out[0]) == {"id": "z", "error": "nope"}


@pytest.mark.parametrize("line", ['{"op":"add"}', '{"op":"x","id":"1"}'])
def test_malformed_ops_report_errors(line: str) -> None:
    assert "error" in _run([line], {}, 1)[0]


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("cmd", ["true"]),
        ("gh-pr", ["fayers-ai/prompts#1", "--repo", "fayers-ai/prompts"]),
        ("gh-issue", ["fayers-ai/prompts#1", "--repo", "fayers-ai/prompts"]),
        ("gh-triage", ["fayers-ai/prompts"]),
    ],
)
def test_every_registered_source_builds(name: str, args: list[str]) -> None:
    found, untils = serve.build_source(name, [*args, "--until", "changed:state"])

    assert found
    assert untils == ["changed:state"]


def test_an_unknown_until_field_stops_the_watch() -> None:
    stub = Stub("pr a", "x", "y")

    def build(_: str, __: object) -> tuple[list[Stub], list[str]]:
        return [stub], ["changed:nope"]

    out: list[str] = []
    line = json.dumps({"op": "add", "id": "a", "source": "pr", "args": []})
    feed = iter([[line], [], []])
    serve.serve(lambda _wait: next(feed, None), build, out.append, interval=0)

    event = json.loads(out[0])
    assert "Unknown field" in event["error"]
    assert "stopped" in event["error"]
    assert len(out) == 1


def test_repeated_failures_stop_the_watch() -> None:
    class Failing(Stub):
        def poll(self) -> dict[str, str]:
            raise RuntimeError("boom")

    def build(_: str, __: object) -> tuple[list[Stub], list[str]]:
        return [Failing("pr a")], ["changed:state"]

    out: list[str] = []
    line = json.dumps({"op": "add", "id": "a", "source": "pr", "args": []})
    feed = iter([[line]] + [[]] * 10)
    serve.serve(lambda _wait: next(feed, None), build, out.append, interval=0)

    assert len(out) == 5
    assert "stopped" in json.loads(out[-1])["error"]


def test_each_entry_uses_its_source_default_interval() -> None:
    slow = Stub("pr a", "x", "y", "z")
    slow.default_interval = 3600.0
    out: list[str] = []
    feed = iter([[_add("a")], [], []])
    serve.serve(lambda _wait: next(feed, None), _build({"a": slow}), out.append)

    assert out == []


def test_an_explicit_interval_overrides_the_default() -> None:
    stub = Stub("pr a", "x", "y")
    stub.default_interval = 3600.0
    out: list[str] = []
    feed = iter([[_add("a")], []])
    serve.serve(
        lambda _wait: next(feed, None), _build({"a": stub}), out.append, interval=0
    )

    assert len(out) == 1


def test_terminal_states_go_through_unreported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []

    def unreported(
        _source: object, untils: list[str], _ended: list[object]
    ) -> list[object]:
        seen.append(untils)
        return []

    monkeypatch.setattr(serve, "_unreported", unreported)
    stub = Stub("pr a", "x", "y")
    out: list[str] = []
    feed = iter([[_add("a")], []])
    serve.serve(
        lambda _wait: next(feed, None), _build({"a": stub}), out.append, interval=0
    )

    assert seen == [["changed:state"]] * 2


def test_a_reported_terminal_state_still_ends_the_watch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Ending(Stub):
        terminal = ("state=y",)
        polls = 0

        def poll(self) -> dict[str, str]:
            Ending.polls += 1
            return super().poll()

    monkeypatch.setattr(serve, "_unreported", lambda *_: [])
    stub = Ending("pr a", "x", "y", "z", "z", "z")
    out = _run([_add("a")], {"a": stub}, 5)

    assert [o["condition"] for o in out] == ["changed:state"]
    assert Ending.polls == 2


def test_an_add_with_only_until_reports_an_error_for_the_id() -> None:
    out: list[str] = []
    line = json.dumps(
        {"op": "add", "id": "a", "source": "gh-pr", "args": ["--until", "ci=pass"]}
    )
    feed = iter([[line], []])
    serve.serve(
        lambda _wait: next(feed, None), serve.build_source, out.append, interval=0
    )

    assert [json.loads(o)["id"] for o in out] == ["a"]
    assert "error" in json.loads(out[0])


def test_an_add_with_author_is_rejected() -> None:
    args = ["--author", "x", "--repo", "o/r", "--until", "merged"]
    with pytest.raises(WatchError, match="discovery"):
        serve.build_source("gh-pr", args)


def test_a_gh_issue_add_with_label_is_rejected() -> None:
    args = ["--repo", "o/r", "--label", "bug", "--until", "closed"]
    with pytest.raises(WatchError, match="discovery"):
        serve.build_source("gh-issue", args)
