"""The test run a repo's gate counts, and what its output must show."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import takewhile
import os
from pathlib import Path
import re
import shlex
from typing import NotRequired, TypedDict

_UV_RUN_OPTIONS = frozenset({"--frozen", "--locked", "--offline", "--no-sync"})


_WRAPPERS = frozenset({"just", "make"})


class _Match(TypedDict):
    pattern: str
    file: NotRequired[str]


class _Gate(TypedDict):
    command: NotRequired[str]
    runner: NotRequired[str]
    ran_tests: NotRequired[list[str]]
    skip_flags: NotRequired[list[str]]
    pattern: NotRequired[str | list[str]]
    all: NotRequired[list[str]]
    any: NotRequired[list[str]]
    match: NotRequired[_Match]
    unless: NotRequired[_Match]


@dataclass(frozen=True)
class _TestRun:
    """What counts as a repo's test run, or the block a broken gate gives."""

    label: str
    command: list[str] | None = None
    patterns: tuple[re.Pattern[str], ...] = ()
    error: str | None = None
    runner: tuple[str, ...] = ()
    ran_tests: tuple[re.Pattern[str], ...] = ()
    skip_flags: tuple[str, ...] = ()
    also: tuple[_TestRun, ...] = ()

    def counts(self, words: list[str]) -> bool:
        """Report whether the words run the gate's test runner with any flags or filter, or match the gate. A gate with no `ran_tests` regex counts only its exact command. A run with a flag from `skip_flags` does not count. A `just` runner counts only the default recipe and recipes with `test` in the name, and also the runs of the ``also`` gates."""
        if self.matches(words):
            return True
        if any(run.counts(words) for run in self.also):
            return True
        if not self.ran_tests or any(
            word == flag or word.startswith(f"{flag}=")
            for word in words
            for flag in self.skip_flags
        ):
            return False
        stripped = _without_uv_run_options(words)
        if self.runner == ("just",) and stripped[:3] == ["uv", "run", "just"]:
            stripped = stripped[2:]
        if not self.runner or stripped[: len(self.runner)] != list(self.runner):
            return False
        if self.runner != ("just",):
            return True
        recipe = stripped[1:2]
        return not recipe or (not recipe[0].startswith("-") and "test" in recipe[0])

    @property
    def scope(self) -> str:
        """What a run may vary, for a block message, or an empty string where only the exact command counts."""
        if not self.ran_tests:
            return ""
        if self.runner == ("just",):
            return " (or a recipe with `test` in its name)"
        return " (any flags or a subset that covers the change)"

    def shows_tests(self, words: list[str], output: str | None) -> bool:
        """Report whether the passing run of the words ran tests: it is the gate's exact command, or its output matches a `ran_tests` regex."""
        return self.matches(words) or bool(
            output and any(regex.search(output) for regex in self.ran_tests)
        )

    def matches(self, words: list[str]) -> bool:
        """Report whether the words are the command, or match a pattern in full, ignoring `uv run` lockfile or sync options."""
        stripped = _without_uv_run_options(words)
        if self.command is not None:
            return stripped == _without_uv_run_options(self.command) or (
                self.command == ["just"]
                and (_just_with_uv_run(words) or stripped == ["uv", "run", "just"])
            )
        return any(
            regex.fullmatch(shlex.join(candidate))
            for candidate in (words, stripped)
            for regex in self.patterns
        )


def _output(result: str | None, redirects: list[str], directory: str) -> str:
    """Return the tool result and the text of each file the run wrote its output to, where readable. A path is expanded with `~` and the environment, and one that still holds a variable, such as a `mktemp` result, is skipped."""
    texts = [result or ""]
    for target in redirects:
        name = os.path.expandvars(os.path.expanduser(target))
        if "$" in name:
            continue
        try:
            texts.append(
                Path(directory, name).read_text(encoding="utf-8", errors="replace")
            )
        except OSError:
            continue
    return "\n".join(texts)


def _runner(command: list[str]) -> tuple[str, ...]:
    """Return the first word of the command and the plain words after it, up to the first option or path."""
    rest = list(takewhile(lambda word: not word.startswith(("-", ".")), command[1:]))
    return (command[0], *rest)


def _from_command(
    command: str,
    runner: str | None = None,
    ran_tests: tuple[re.Pattern[str], ...] = (),
    skip_flags: tuple[str, ...] = (),
    also: tuple[_TestRun, ...] = (),
) -> _TestRun:
    """Return the test run of an exact command, counting runs of ``runner``, else of the command's first word and subcommand."""
    words = shlex.split(command)
    return _TestRun(
        f"`{command}`",
        words,
        runner=tuple(runner.split()) if runner else _runner(words),
        ran_tests=ran_tests,
        skip_flags=skip_flags,
        also=also,
    )


def _from_gate(
    gate: _Gate,
    source: Path,
    wrappers: tuple[str, ...] = (),
    also: tuple[_TestRun, ...] = (),
) -> _TestRun:
    """Return the test run of a gate from the source file, with an error where a pattern does not compile. A runner that wraps others, such as `just`, also takes the ``wrappers`` patterns and the ``also`` runs."""
    if "command" in gate:
        runner = gate.get("runner")
        wraps = shlex.split(runner or gate["command"])[0] in _WRAPPERS
        patterns = [*gate.get("ran_tests", []), *(wrappers if wraps else ())]
        try:
            return _from_command(
                gate["command"],
                runner,
                tuple(map(re.compile, patterns)),
                tuple(gate.get("skip_flags", [])),
                also if wraps else (),
            )
        except re.error as error:
            return _TestRun(
                "",
                error=f"MUST fix the test gate ran_tests pattern in {source}: {error}.",
            )
    pattern = gate.get("pattern", [])
    regexes = [pattern] if isinstance(pattern, str) else pattern
    compiled = []
    for regex in regexes:
        try:
            compiled.append(re.compile(regex))
        except re.error as error:
            return _TestRun(
                "",
                error=f"MUST fix the test gate pattern `{regex}` in {source}: {error}.",
            )
    return _TestRun(
        "a command matching " + " or ".join(f"`{regex}`" for regex in regexes),
        patterns=tuple(compiled),
    )


def _without_uv_run_options(words: list[str]) -> list[str]:
    """Drop the lockfile or sync options that directly follow a leading `uv run`."""
    if words[:2] != ["uv", "run"]:
        return words
    index = 2
    while index < len(words) and words[index] in _UV_RUN_OPTIONS:
        index += 1
    return [*words[:2], *words[index:]]


def _just_with_uv_run(words: list[str]) -> bool:
    """Report whether the words are `just --set uv_run <value>` with a value of `uv run` and only lockfile or sync options."""
    if len(words) != 4 or words[:3] != ["just", "--set", "uv_run"]:
        return False
    value = words[3].split()
    return value[:2] == ["uv", "run"] and _UV_RUN_OPTIONS.issuperset(value[2:])
