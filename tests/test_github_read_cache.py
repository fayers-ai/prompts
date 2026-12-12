"""Tests for the on-disk cache of GitHub reads."""

from __future__ import annotations

from llm_prompts.github.read_cache import cached_read


def test_repeated_read_is_fetched_once_until_it_expires_or_its_variables_change() -> (
    None
):
    now = [100.0]
    calls: list[str] = []

    def read(variables: dict[str, str | int]) -> str | None:
        def fetch() -> str:
            calls.append("x")
            return f"answer{len(calls)}"

        return cached_read("query { a }", variables, 30, fetch, lambda: now[0])

    assert read({"n": 1}) == "answer1"
    assert read({"n": 1}) == "answer1"
    assert read({"n": 2}) == "answer2"
    now[0] += 31
    assert read({"n": 1}) == "answer3"


def test_failed_read_is_not_stored() -> None:
    answers = iter([None, "ok"])
    assert cached_read("q", {}, 30, lambda: next(answers)) is None
    assert cached_read("q", {}, 30, lambda: next(answers)) == "ok"
