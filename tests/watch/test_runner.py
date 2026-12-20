"""Tests for watching several sources at once."""

from __future__ import annotations

import itertools
from types import SimpleNamespace
from typing import TYPE_CHECKING, ClassVar

import pytest

from llm_prompts.watch.core import runner
from llm_prompts.watch.core.runner import watch
from llm_prompts.watch.core.source import AuthError, Fields, WatchError

if TYPE_CHECKING:
    from collections.abc import Callable


@pytest.fixture
def loop_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Advance the watch's clock one second per poll loop, so a timeout counts loops."""
    clock = SimpleNamespace(now=0.0)

    def sleep(_: float) -> None:
        clock.now += 1

    monkeypatch.setattr(
        runner, "time", SimpleNamespace(time=lambda: clock.now, sleep=sleep)
    )


class StubSource:
    default_interval = 0.0
    aliases: ClassVar[dict[str, list[str]]] = {}

    def __init__(self, label: str, *states: str) -> None:
        self.label, self.states, self.state = label, iter(states), ""

    def describe(self) -> str:
        return self.label

    def poll(self) -> Fields:
        self.state = next(self.states, self.state)
        return {"state": self.state}


def test_watch_stops_when_any_source_matches(
    capsys: pytest.CaptureFixture[str],
) -> None:
    sources = [StubSource("a", "x", "x"), StubSource("b", "x", "done")]

    assert watch(sources, ["state=done"], interval=0, timeout=5) == 0
    assert capsys.readouterr().out == "b: state=done\n"


def test_watch_with_require_all_waits_for_every_source(
    capsys: pytest.CaptureFixture[str],
) -> None:
    sources = [StubSource("a", "x", "done"), StubSource("b", "x", "x", "done")]

    assert watch(sources, ["state=done"], interval=0, timeout=5, require_all=True) == 0
    assert capsys.readouterr().out == "a: state=done\nb: state=done\n"


def test_watch_stops_at_the_first_match_before_reading_a_later_missing_field(
    capsys: pytest.CaptureFixture[str],
) -> None:
    class FieldsSource(StubSource):
        polls = iter([{"exit": "1", "detail": "pending"}, {"exit": "0"}])

        def poll(self) -> Fields:
            return next(self.polls)

    source = FieldsSource("a")

    assert watch([source], ["exit=0", "detail=ready"], interval=0, timeout=5) == 0
    assert capsys.readouterr().out == "a: exit=0\n"


def test_watch_stops_on_an_early_match_before_polling_a_failing_source() -> None:
    sources = [StubSource("a", "done"), StubSource("b")]

    assert watch(sources, ["state=done"], interval=0, timeout=5) == 0


@pytest.mark.parametrize(
    ("until", "states", "expected"),
    [
        (
            "changed:state",
            ("x", "y", "y", "z"),
            ["a: changed:state (state=y)", "a: changed:state (state=z)"],
        ),
        (
            "changed:state",
            ("x", "y", "z"),
            ["a: changed:state (state=y)", "a: changed:state (state=z)"],
        ),
        ("state=done", ("x", "done", "done", "x", "done"), ["a: state=done"] * 2),
    ],
)
@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_prints_each_change_once_and_exits_only_on_timeout(
    capsys: pytest.CaptureFixture[str],
    until: str,
    states: tuple[str, ...],
    expected: list[str],
) -> None:
    source = StubSource("a", *states)

    assert watch([source], [until], interval=0, timeout=10, follow=True) == 124
    assert capsys.readouterr().out.splitlines()[:-1] == expected


class LabelledSource:
    default_interval = 0.0
    aliases: ClassVar[dict[str, list[str]]] = {}

    def __init__(self, *states: tuple[str, str]) -> None:
        self.states, self.state = iter(states), states[0]

    def describe(self) -> str:
        return "pr"

    def poll(self) -> Fields:
        self.state = next(self.states, self.state)
        return dict(zip(("labels", "ci"), self.state, strict=True))


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_reports_each_newly_added_matching_label_once(
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = LabelledSource(
        ("", "pending"),
        ("blocked:checks", "pending"),
        ("blocked:checks", "fail"),
        ("blocked:checks,docs", "fail"),
        ("blocked:checks,blocked:conflicts,docs", "fail"),
        ("blocked:conflicts,docs", "fail"),
        ("blocked:checks,blocked:conflicts,docs", "pass"),
    )

    assert (
        watch([source], ["label=blocked:*"], interval=0, timeout=10, follow=True) == 124
    )
    assert capsys.readouterr().out.splitlines()[:-1] == [
        "pr: label=blocked:* (labels=blocked:checks)",
        "pr: label=blocked:* (labels=blocked:checks,blocked:conflicts,docs)",
        "pr: label=blocked:* (labels=blocked:checks,blocked:conflicts,docs)",
    ]


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_reports_labels_added_on_consecutive_polls(
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = LabelledSource(
        ("", "pending"),
        ("blocked:checks", "pending"),
        ("blocked:checks,blocked:conflicts", "pending"),
    )

    assert (
        watch([source], ["label=blocked:*"], interval=0, timeout=10, follow=True) == 124
    )
    assert capsys.readouterr().out.splitlines()[:-1] == [
        "pr: label=blocked:* (labels=blocked:checks)",
        "pr: label=blocked:* (labels=blocked:checks,blocked:conflicts)",
    ]


class ReviewLikeSource:
    default_interval = 0.0
    aliases: ClassVar[dict[str, list[str]]] = {
        "merged": ["merged=true"],
        "update": ["changed:approvals"],
    }
    terminal: ClassVar[list[str]] = ["merged=true"]

    def __init__(self, *states: tuple[str, str]) -> None:
        self.states, self.state = iter(states), states[0]

    def describe(self) -> str:
        return "review"

    def poll(self) -> Fields:
        self.state = next(self.states, self.state)
        return dict(zip(("approvals", "merged"), self.state, strict=True))


@pytest.mark.parametrize(
    ("untils", "expected"),
    [
        (
            ["update", "merged"],
            ["review: update (approvals=a)", "review: merged (merged=true)"],
        ),
        (["update"], ["review: update (approvals=a)", "review: merged=true"]),
    ],
)
def test_watch_follow_exits_after_printing_a_terminal_state(
    capsys: pytest.CaptureFixture[str], untils: list[str], expected: list[str]
) -> None:
    states = [("", "false"), ("a", "false"), ("a", "false"), ("a", "true")]
    source = ReviewLikeSource(*states)

    assert watch([source], untils, interval=0, timeout=5, follow=True) == 0
    assert capsys.readouterr().out.splitlines() == expected


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_prints_every_condition_that_matches_in_one_poll(
    capsys: pytest.CaptureFixture[str],
) -> None:
    class OpenReview(ReviewLikeSource):
        terminal: ClassVar[list[str]] = []

    source = OpenReview(("", "false"), ("a", "true"), ("a", "true"))

    untils = ["update", "merged"]
    assert watch([source], untils, interval=0, timeout=10, follow=True) == 124
    assert capsys.readouterr().out.splitlines()[:-1] == [
        "review: update (approvals=a)",
        "review: merged (merged=true)",
    ]


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_prints_a_terminal_state_that_matches_with_an_until(
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = ReviewLikeSource(("", "false"), ("a", "true"))

    assert watch([source], ["update"], interval=0, timeout=5, follow=True) == 0
    assert capsys.readouterr().out.splitlines() == [
        "review: update (approvals=a)",
        "review: merged=true",
    ]


@pytest.mark.usefixtures("loop_clock")
def test_watch_without_follow_exits_nonzero_on_a_terminal_state(
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = ReviewLikeSource(("", "false"), ("", "true"))

    assert watch([source], ["update"], interval=0, timeout=5) == 1
    assert capsys.readouterr().out.splitlines() == ["review: merged=true"]


@pytest.mark.usefixtures("loop_clock")
def test_watch_without_follow_prefers_an_until_match_over_a_terminal_state(
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = ReviewLikeSource(("", "false"), ("a", "true"))

    assert watch([source], ["update"], interval=0, timeout=5) == 0
    assert capsys.readouterr().out.splitlines()[0] == "review: update (approvals=a)"


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_keeps_watching_until_every_source_is_terminal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    done = ReviewLikeSource(("", "false"), ("a", "true"))
    open_ = ReviewLikeSource(
        ("", "false"), ("", "false"), ("", "false"), ("b", "false")
    )

    assert watch([done, open_], ["update"], interval=0, timeout=10, follow=True) == 124
    assert capsys.readouterr().out.splitlines()[:-1] == [
        "review: update (approvals=a)",
        "review: merged=true",
        "review: update (approvals=b)",
    ]


@pytest.mark.usefixtures("loop_clock")
def test_watch_discover_rejoins_a_source_that_ended_and_is_listed_again(
    capsys: pytest.CaptureFixture[str],
) -> None:
    class Ending(StubSource):
        terminal: ClassVar[list[str]] = ["state=closed"]

    runs = iter(
        [[Ending("pr", "open", "closed")], [], [Ending("pr", "open", "closed")]]
    )

    def listed() -> list[Ending]:
        return next(runs, [])

    watch([], ["changed:state"], interval=0, timeout=10, follow=True, discover=listed)

    assert (
        capsys.readouterr().out.splitlines() == ["pr: changed:state (state=closed)"] * 2
    )


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_skips_a_terminal_line_that_a_changed_match_already_shows(
    capsys: pytest.CaptureFixture[str],
) -> None:
    class Ending(StubSource):
        terminal: ClassVar[list[str]] = ["state=closed"]

    source = Ending("pr", "open", "closed")

    assert watch([source], ["changed:state"], interval=0, timeout=5, follow=True) == 0
    assert capsys.readouterr().out.splitlines() == ["pr: changed:state (state=closed)"]


class FailingSource(StubSource):
    def poll(self) -> Fields:
        raise RuntimeError("gone")


def test_watch_prints_the_polled_sources_at_a_passed_timeout_before_failing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    sources = [StubSource("a", "x"), FailingSource("b"), StubSource("c", "y")]

    assert watch(sources, ["state=done"], interval=0, timeout=0) == 1
    assert capsys.readouterr().out.splitlines() == [
        "a: timeout (state=x)",
        "c: timeout (state=y)",
    ]


class FlakySource(StubSource):
    def __init__(self, label: str, *states: str | None) -> None:
        super().__init__(label)
        self.script = iter(states)

    def poll(self) -> Fields:
        state = next(self.script, "x")
        if state is None:
            raise WatchError("GitHub request failed.")
        return {"state": state}


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_retries_a_failed_poll_on_the_next_poll(
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = FlakySource("a", "x", None, None, "done")

    assert watch([source], ["state=done"], interval=0, timeout=10, follow=True) == 124
    captured = capsys.readouterr()
    assert "a: state=done" in captured.out
    assert captured.err.count("GitHub request failed.") == 2


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_fails_after_repeated_consecutive_poll_failures() -> None:
    source = FlakySource("a", "x", *[None] * runner.MAX_CONSECUTIVE_FAILURES)

    assert watch([source], ["state=done"], interval=0, timeout=50, follow=True) == 1


def flaky_discovery(*runs: list[StubSource] | None) -> Callable[[], list[StubSource]]:
    script = iter(runs)

    def listed() -> list[StubSource]:
        found = next(script, [])
        if found is None:
            raise WatchError("GitHub request failed.")
        return found

    return listed


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_retries_a_failed_discovery_on_the_next_poll(
    capsys: pytest.CaptureFixture[str],
) -> None:
    listed = flaky_discovery(None, [StubSource("pr", "open", "done")])

    assert (
        watch([], ["state=done"], interval=0, timeout=10, follow=True, discover=listed)
        == 124
    )
    captured = capsys.readouterr()
    assert "pr: state=done" in captured.out
    assert captured.err.count("GitHub request failed.") == 1


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_fails_after_repeated_consecutive_discovery_failures() -> None:
    listed = flaky_discovery(*[None] * runner.MAX_CONSECUTIVE_FAILURES)

    assert (
        watch([], ["state=done"], interval=0, timeout=50, follow=True, discover=listed)
        == 1
    )


def test_watch_reports_only_the_new_items_of_a_changed_list_field(
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = StubSource("a", "r1,r2", "r1,r2,i3")

    assert watch([source], ["changed:state"], interval=0, timeout=5) == 0
    assert capsys.readouterr().out == "a: changed:state (state=i3)\n"


def test_follow_revisits_each_source_within_the_interval_however_many_there_are(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Polls start together, so a poll round takes one poll's time, not the sum."""
    import threading

    count, took, interval = 4, 6.0, 10.0
    clock = SimpleNamespace(now=0.0)
    barrier = threading.Barrier(count, timeout=2)
    starts: list[float] = []
    serial: list[float] = []

    class SlowSource(StubSource):
        def __init__(self, label: str, first: bool) -> None:
            super().__init__(label)
            self.first = first

        def poll(self) -> Fields:
            start = clock.now
            if self.first:
                starts.append(start)
            try:
                barrier.wait()
            except threading.BrokenBarrierError:
                serial.append(start)
                raise
            clock.now = max(clock.now, start + took)
            return {"state": "x"}

    def sleep(seconds: float) -> None:
        clock.now += seconds

    monkeypatch.setattr(
        runner, "time", SimpleNamespace(time=lambda: clock.now, sleep=sleep)
    )
    sources = [SlowSource(str(i), i == 0) for i in range(count)]

    watch(sources, ["state=done"], interval=interval, timeout=100, follow=True)

    gaps = [b - a for a, b in itertools.pairwise(starts)]
    assert not serial
    assert gaps
    assert max(gaps) <= interval + 0.5


class RejectedSource(StubSource):
    def poll(self) -> Fields:
        raise AuthError("GitHub token rejected: HTTP 401 Bad credentials for a.")


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_fails_at_once_on_a_rejected_token(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        watch([RejectedSource("a")], ["state=done"], interval=0, timeout=0, follow=True)
        == 1
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "watch: GitHub token rejected: HTTP 401 Bad credentials" in captured.err
    assert "Retrying" not in captured.err


@pytest.mark.usefixtures("loop_clock")
def test_watch_follow_prints_nothing_when_one_source_has_a_rejected_token(
    capsys: pytest.CaptureFixture[str],
) -> None:
    sources = [StubSource("a", "done"), RejectedSource("b")]

    assert watch(sources, ["state=done"], interval=0, timeout=0, follow=True) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "GitHub token rejected" in captured.err
