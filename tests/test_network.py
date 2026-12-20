"""Tests for transient network failure retries."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime

import pytest
from conftest import FakeSubprocess

from llm_prompts.git import network


@pytest.mark.parametrize(
    ("stderr", "transient"),
    [
        ("fatal: unable to access 'u': Could not resolve host: github.com", True),
        ("fatal: unable to access 'u': Failed to connect to github.com", True),
        ("fatal: unable to access 'u': Couldn't connect to server", True),
        ("error: RPC failed; curl 56 recv failure", True),
        ("fatal: unable to access 'u': The requested URL returned error: 503", True),
        ("HTTP 502: Bad Gateway", True),
        ("gh: You have exceeded a secondary rate limit. (HTTP 403)", True),
        ("GraphQL: API rate limit exceeded for user ID 1", True),
        ("GraphQL: API rate limit already exceeded for user ID 1.", True),
        ("HTTP 429: Too Many Requests", True),
        ("fatal: unable to access 'u': The requested URL returned error: 429", True),
        ("GraphQL: Something went wrong while executing your query on 2026", True),
        ("fatal: unable to access 'u': The requested URL returned error: 403", False),
        ("fatal: repository 'u' not found: HTTP 404", False),
        ("fatal: bad object 5028f1a6c0de", False),
    ],
)
def test_transient_failure_pattern(stderr: str, transient: bool) -> None:
    assert bool(network.TRANSIENT_FAILURE.search(stderr)) is transient


def _limited(message: str) -> subprocess.CalledProcessError:
    return subprocess.CalledProcessError(1, "gh", stderr=message)


def test_secondary_limit_waits_a_minute_before_the_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(network, "sleep", sleeps.append)
    failures = [
        _limited(
            "GraphQL: API rate limit already exceeded for user ID 1."
            " This is a secondary limit. Retry in a minute."
        )
    ]

    def call() -> str:
        if failures:
            raise failures.pop()
        return "ok"

    assert network.with_retries(call) == "ok"
    assert sleeps == [60.0]


def test_hourly_limit_waits_until_the_reset_within_the_budget() -> None:
    now = datetime(2026, 12, 17, 23, 59, 0, tzinfo=UTC)

    assert (
        network.rate_limit_wait(
            "API rate limit exceeded. The limit resets at 2026-12-17T23:59:40Z", now
        )
        == 40.0
    )
    assert network.rate_limit_wait("fatal: bad object", now) is None


def test_hourly_limit_beyond_the_budget_is_returned_without_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(network, "sleep", sleeps.append)
    monkeypatch.setattr(network, "rate_limit_wait", lambda _s: 3000.0)

    def call() -> str:
        raise _limited("GraphQL: API rate limit exceeded for user ID 1.")

    with pytest.raises(subprocess.CalledProcessError):
        network.with_retries(call)
    assert sleeps == []


def test_with_retries_retries_a_rate_limit_gh_printed_to_stdout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(network, "sleep", lambda _: None)
    failures = [
        subprocess.CalledProcessError(
            1, "gh", stderr="", output='{"message":"API rate limit exceeded"}'
        )
    ]

    def call() -> str:
        if failures:
            raise failures.pop()
        return "ok"

    assert network.with_retries(call) == "ok"


def test_with_retries_retries_a_transient_failure() -> None:
    failures = [
        subprocess.CalledProcessError(128, "git", stderr="Connection reset by peer")
    ]

    def call() -> str:
        if failures:
            raise failures.pop()
        return "ok"

    assert network.with_retries(call) == "ok"


def test_with_retries_retries_a_timeout_and_gives_up_after_the_last_attempt() -> None:
    attempts = 0

    def call() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < network.NETWORK_ATTEMPTS:
            raise subprocess.TimeoutExpired("git", 30)
        return "ok"

    assert network.with_retries(call) == "ok"

    def always_times_out() -> str:
        raise subprocess.TimeoutExpired("git", 30)

    with pytest.raises(subprocess.TimeoutExpired):
        network.with_retries(always_times_out)


def test_run_with_retries_never_waits_on_a_terminal_prompt(
    fake_subprocess: FakeSubprocess,
) -> None:
    network.run_with_retries(["git", "fetch"], env={"KEEP": "1"})
    network.run_with_retries(["git", "fetch"], input="data")
    (_, plain), (_, with_input) = fake_subprocess.calls
    assert plain["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert plain["env"]["KEEP"] == "1"
    assert plain["stdin"] == subprocess.DEVNULL
    assert with_input["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert "stdin" not in with_input
