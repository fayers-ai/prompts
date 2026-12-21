"""gate_run helpers of the commit guard."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import replace
from typing import TYPE_CHECKING, cast

from cline_hooks.handlers.search_scope import effective_cwd

from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.guards.receipts import ReceiptStore, ref_gate, tree_fingerprint

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from cline_hooks.handlers.commands import (
        ParsedCommand,
    )


from .base import _repo
from .gates.run import (  # ruff: ignore[unused-import]
    _UV_RUN_OPTIONS,
    _WRAPPERS,
    _Gate,
    _Match,
    _output,
    _runner,
    _TestRun,
    _from_command,
    _from_gate,
    _just_with_uv_run,
    _without_uv_run_options,
)

TEST_COMMAND_ENV = "PI_CONTEXT_TEST_CMD"


_TIMEOUT_VALUE_OPTIONS = frozenset({"-k", "--kill-after", "-s", "--signal"})


_ENV_FLAGS = frozenset({"-i", "--ignore-environment"})


_ENV_VALUE_OPTIONS = frozenset({"-u", "--unset"})


_LOCKFILE_TOOLS = {
    "uv.lock": ("uv",),
    "pnpm-lock.yaml": ("pnpm", "node"),
    "package-lock.json": ("npm", "node"),
    "Cargo.lock": ("cargo", "rustc"),
    "yarn.lock": ("yarn", "node"),
    "bun.lock": ("bun",),
    "bun.lockb": ("bun",),
}


def _installed(command: str, toplevel: Path) -> bool:
    """Return whether the command's program is an executable path from the repo top level, or on PATH."""
    program = shlex.split(command)[0]
    return (
        shutil.which(str(toplevel / program) if "/" in program else program) is not None
    )


def _gate_files(toplevel: Path, removed: set[str]) -> Callable[[str], bool]:
    """Return the check of whether a path from the repo top level counts for gate detection: it is on disk under its exact name, not in ``removed`` and, on an orphan branch, in the index too."""

    def git(*args: str) -> str:
        return os.fsdecode(
            subprocess.run(
                ["git", "-C", str(toplevel), *args], capture_output=True, check=False
            ).stdout
        )

    orphan = not git("rev-parse", "-q", "--verify", "HEAD") and git(
        "for-each-ref", "--count=1", "refs/heads"
    )
    return lambda name: (
        not _removed(toplevel / name, toplevel, removed)
        and toplevel / name in (toplevel / name).parent.glob("*")
        and (not orphan or bool(git("ls-files", "-z", "--", name)))
    )


def _removed(path: Path, toplevel: Path, removed: set[str]) -> bool:
    """Return whether the path is one of the ``removed`` repo-relative names, or a directory holding only files among them."""
    if not removed:
        return False
    files = (
        [path] if not path.is_dir() else [f for f in path.rglob("*") if not f.is_dir()]
    )
    return bool(files) and all(
        f.relative_to(toplevel).as_posix() in removed for f in files
    )


def _detected_gate(toplevel: Path, removed: set[str]) -> _TestRun | None:
    """Return the test run of the gate overlay, then core, test-gates.json detects without the ``removed`` paths, or None."""
    from llm_prompts.render.overlay import TEST_GATES, merged_test_gates

    present = _gate_files(toplevel, removed)

    gates = [
        (cast("_Gate", gate), root / TEST_GATES)
        for root in prompt_roots()
        for gate in merged_test_gates([root])
    ]
    wrappers = tuple(regex for gate, _ in gates for regex in gate.get("ran_tests", []))
    found: list[tuple[_Gate, Path]] = []
    for gate, source in gates:
        if "command" not in gate and "pattern" not in gate:
            continue
        if "command" in gate and not _installed(gate["command"], toplevel):
            continue
        every = gate.get("all", [])
        some = gate.get("any")
        if not all(map(present, every)):
            continue
        if some is not None and not any(map(present, some)):
            continue
        named = next((n for n in [*every, *(some or [])] if present(n)), None)
        if any(
            rule
            and wanted
            != bool(
                (file := rule.get("file") or named)
                and present(file)
                and re.search(
                    rule["pattern"],
                    (toplevel / file).read_text(encoding="utf-8", errors="replace"),
                    re.MULTILINE,
                )
            )
            for rule, wanted in ((gate.get("match"), True), (gate.get("unless"), False))
        ):
            continue
        found.append((gate, source))
    if not found:
        return None
    first, source = found[0]
    others = tuple(
        _from_gate(gate, src)
        for gate, src in found[1:]
        if "command" in gate and shlex.split(gate["command"])[0] not in _WRAPPERS
    )
    return _from_gate(first, source, wrappers, others)


def _configured_gate(command: str) -> _TestRun:
    """Return the test run of the env setting's command, with the `ran_tests` and `skip_flags` of the gate that has the same runner."""
    from llm_prompts.render.overlay import TEST_GATES, merged_test_gates

    plain = _from_command(command)
    for root in prompt_roots():
        for entry in merged_test_gates([root]):
            gate = cast("_Gate", entry)
            if (
                "command" in gate
                and _runner(shlex.split(gate["command"])) == plain.runner
            ):
                found = _from_gate(gate, root / TEST_GATES)
                return replace(
                    found, label=plain.label, command=plain.command, runner=plain.runner
                )
    return plain


def _test_gate(
    toplevel: Path, removed: set[str] | None = None, ref: str | None = None
) -> _TestRun | None:
    """Return the repo's test run: the env setting as a command, else the gate detected without the ``removed`` paths, in the tree of ``ref`` where given, else None."""
    configured = os.environ.get(TEST_COMMAND_ENV)
    return (
        _configured_gate(configured)
        if configured
        else ref_gate(toplevel, ref)
        if ref
        else _detected_gate(toplevel, removed or set())
    )


def _run_fingerprint(toplevel: Path, ref: str | None = None) -> str:
    """Return the fingerprint of the tree, or of ``ref``'s tree, with the versions of the tools of each lockfile."""
    tools = [
        tool
        for lockfile, lockfile_tools in _LOCKFILE_TOOLS.items()
        if (toplevel / lockfile).exists()
        for tool in lockfile_tools
    ]
    return tree_fingerprint(toplevel, tools, ref)


def _run_key(toplevel: Path, directory: str, words: list[str]) -> str:
    """Return the receipt key of a test run: its directory relative to the repo, then its command."""
    return (
        f"{os.path.relpath(os.path.realpath(directory), toplevel)}\0{shlex.join(words)}"
    )


def _changes_run(assignment: str) -> bool:
    """Report whether a `NAME=VALUE` word sets PATH, a `JUST_*` variable or PYTEST_ADDOPTS, which can change what the test run does."""
    name = assignment.partition("=")[0]
    return name in {"PATH", "PYTEST_ADDOPTS"} or name.startswith("JUST_")


def _prefix_assignments(line: str, cmd: ParsedCommand) -> list[str]:
    """Return the `NAME=VALUE` words that directly precede the command in its segment of the line."""
    start = cmd.name_end - len(cmd.typed_name or cmd.name)
    segment = re.split(r"[;&|(){}\n]", line[: max(start, 0)])[-1]
    return [word for word in segment.split() if re.match(r"\w+=", word)]


def _gate_words(words: list[str]) -> list[str]:
    """Drop a leading `timeout [options] <duration>` and `env` with only `-i`, `-u <name>` or `<name>=<value>` from the words. An `env` that sets PATH, a `JUST_*` variable or PYTEST_ADDOPTS stays."""
    if not words:
        return words
    if words[0] == "env":
        index = 1
        while index < len(words):
            word = words[index]
            if word in _ENV_VALUE_OPTIONS:
                index += 2
            elif (
                word in _ENV_FLAGS
                or word.startswith("--unset=")
                or (not word.startswith("-") and "=" in word)
            ):
                index += 1
            else:
                break
        rest = words[index:]
        if any("=" in word and _changes_run(word) for word in words[1:index]):
            return words
        return _gate_words(rest) if rest and not rest[0].startswith("-") else words
    if words[0] != "timeout":
        return words
    index = 1
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in _TIMEOUT_VALUE_OPTIONS else 1
    return _gate_words(words[index + 1 :])


def _step(
    commands: list[ParsedCommand], index: int, roots: list[str]
) -> tuple[Path, str, list[str]] | None:
    """Return the repo top level, directory and gate words of the command at ``index``, or None outside a repo. The words name the program as typed, or by its basename where only that matches the gate."""
    cmd = commands[index]
    directory = effective_cwd(commands, index, roots[0] if roots else os.getcwd())
    repo = _repo(directory)
    if not repo:
        return None
    typed, base = (
        _gate_words([name, *cmd.words])
        for name in (cmd.typed_name or cmd.name, cmd.name)
    )
    gate = typed != base and _test_gate(repo[0])
    return (
        repo[0],
        directory,
        base if gate and not gate.matches(typed) and gate.matches(base) else typed,
    )


def _gate_run(
    commands: list[ParsedCommand],
    index: int,
    roots: list[str],
    line: str,
    result: tuple[str | None] | None = None,
) -> tuple[Path, str, list[str]] | None:
    """Return the repo top level, directory and words of the command at ``index`` where it is the repo's test run, else None. Where ``result`` is the one-item tuple of a call's tool result, a run that is not the exact command must also show in the ``result`` and the files it wrote that tests passed."""
    if any(_changes_run(word) for word in _prefix_assignments(line, commands[index])):
        return None
    step = _step(commands, index, roots)
    gate = step and _test_gate(step[0])
    return (
        step
        if step
        and gate
        and gate.counts(step[2])
        and (
            result is None
            or gate.shows_tests(
                step[2],
                _output(result[0], commands[index].redirect_outputs, step[1]),
            )
        )
        else None
    )


_RUN_SETTINGS = re.compile(rf"{TEST_COMMAND_ENV}|PYTEST_ADDOPTS|JUST_\w*")


def run_test_receipt(directory: Path, command: str) -> int:
    """Run a shell command in the directory and return its exit code, storing the repo's test receipt where it is the repo's detected test command and it passed without changing the files.

    A pass that changed the files returns 1.
    """
    repo = _repo(str(directory))
    gate = repo and _detected_gate(repo[0], set())
    try:
        words = shlex.split(command)
    except ValueError:
        words = []
    before = (
        repo
        and gate
        and gate.command
        and not gate.error
        and gate.matches(words)
        and not any(map(_RUN_SETTINGS.fullmatch, os.environ))
        and tree_fingerprint(repo[0])
    )
    code = subprocess.run(  # ruff: ignore[subprocess-popen-with-shell-equals-true]
        command, shell=True, cwd=directory, check=False
    ).returncode
    if code or not repo or not before:
        return code
    if tree_fingerprint(repo[0]) != before:
        sys.stderr.write(
            f"`{command}` changed files, so no test receipt was stored. Commit or drop the changes, then run it again.\n"
        )
        return 1
    receipts = ReceiptStore()
    receipts.record(repo[0], before)
    receipts.record(
        repo[0], _run_fingerprint(repo[0]), _run_key(repo[0], str(directory), words)
    )
    return 0
