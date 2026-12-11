"""decide helpers of the commit guard."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from llm_prompts.guards.shell.nodes import shell_nodes

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import (
        ParsedCommand,
    )


_UNCHAINED = re.compile(r";|\||\n|(?<![&<>])&(?![&>])")


_EXIT_SEPARATOR = re.compile(r"[;\n]\s*(?:(\w+)=\$\?\s*[;\n]\s*)?$")


_READ_ONLY_AFTER_TEST = frozenset({"echo", "printf", "true", "pwd", "ls", "cat"})


_SILENT_SETUP = frozenset({"cd", "rm", "mkdir", "touch"})


_MKTEMP_SETUP = re.compile(r"(\w+)=\$\(mktemp(?:\s+-[-\w.=]*)*\)")


_BOTH_STREAMS = re.compile(r"&>|(?<![02-9&])>\s*[^&\s]+\s+2>&1")


def _decided(
    commands: list[ParsedCommand], line: str, tool_result: str | None, *, started: bool
) -> list[int]:
    """Return the indexes of the unpiped steps whose result decides the shell call: the last step, every step joined by `&&` that only read-only steps writing no file follow, or the only simple command after the last `;` or newline before the first `; echo` of its exit status, redirected to a file, whose printed line in the result shows 0, unchecked where the call has only started. That line is the last one, or the first one where more steps follow the echo, and those steps do not count against the run when the run sends both streams to a file."""
    steps = [index for index, cmd in enumerate(commands) if cmd.name != "cd"]
    echoed = _exit_echo(commands, line)
    end = len(commands)
    if steps and echoed:
        separator, echo_start, status_line = echoed
        start = _echoed_step_start(line, separator, echo_start)
        steps = [i for i in steps if start is not None and commands[i].name_end > start]
        if len(steps) < 2 or not commands[steps[0]].redirect_outputs:
            return []
        later = (end := steps[1] + 1) < len(commands)
        codes = status_line.findall(tool_result or "")
        if (later and not _BOTH_STREAMS.search(line[start:separator])) or (
            not started and (codes[:1] if later else codes[-1:]) != ["0"]
        ):
            return []
        steps = steps[:1]
    elif _UNCHAINED.search(line):
        steps = steps[-1:]
    return [
        index
        for index in steps
        if not commands[index].piped_from
        and not any(other.piped_from is commands[index] for other in commands)
        and not any(
            later.name not in _READ_ONLY_AFTER_TEST
            or any(target != "/dev/null" for target in later.redirect_outputs)
            for later in commands[index + 1 : end]
        )
    ]


def _is_operator(node: Any, *ops: str) -> bool:
    """Report whether the bashlex node is one of the operators ``ops``."""
    return node is not None and node.kind == "operator" and node.op in ops


def _exit_echo(
    commands: list[ParsedCommand], line: str
) -> tuple[int, int, re.Pattern[str]] | None:
    """Return the `;` or newline before the first `echo` of the exit status, where that echo starts, and the pattern of the line it prints with the status as its group, or None. The echo prints `$?` directly, or a variable set to `$?` in the step before it, once in its words, and writes to no file."""
    for cmd in commands[1:]:
        echo_start = cmd.name_end - len(cmd.typed_name or cmd.name)
        separator = _EXIT_SEPARATOR.search(line, 0, echo_start)
        if cmd.name != "echo" or cmd.redirect_outputs or not separator:
            continue
        name = separator[1]
        text = " ".join(cmd.words)
        status = re.compile(rf"\$(?:\{{{name}\}}|{name}\b)" if name else r"\$\?")
        if len(parts := status.split(text)) == 2:
            line_pattern = rf"(?m)^{re.escape(parts[0])}(\d+){re.escape(parts[1])}$"
            return separator.start(), echo_start, re.compile(line_pattern)
    return None


def _silent_setup(line: str, part: Any) -> bool:
    """Report whether the bashlex command ``part`` is a setup step: a command in ``_SILENT_SETUP`` with no redirect or substitution, a `NAME=$(mktemp [options])` assignment, or an `echo` of a variable such an assignment sets."""
    if getattr(part, "kind", None) != "command":
        return False
    text = line[slice(*part.pos)]
    temp_names = {match[1] for match in _MKTEMP_SETUP.finditer(line)}
    return bool(
        (
            getattr(part.parts[0], "word", None) in _SILENT_SETUP
            and not re.search(r"[<>`]|\$\(", text)
        )
        or _MKTEMP_SETUP.fullmatch(text)
        or (
            (echoed := re.fullmatch(r'echo ("?)\$\{?(\w+)\}?\1', text))
            and echoed[2] in temp_names
        )
    )


def _echoed_step_start(line: str, separator: int, echo_start: int) -> int | None:
    """Return where the step before the `; echo` at ``separator`` starts, or None unless that step is one simple command that only `;`, a newline or `<setup> ... &&` steps separate from earlier steps, where each setup step passes ``_silent_setup``. Where steps follow the echo, only setup steps may come before the run."""
    if (nodes := shell_nodes(line)) is None:
        return None
    parts: list[Any] = []
    for node in nodes:
        parts += [None, *(node.parts if node.kind == "list" else [node])]
    starts = [-1 if part is None else part.pos[0] for part in parts]
    echo = next((i for i, pos in enumerate(starts) if pos > separator), len(parts))
    before = echo - 3
    while (
        before > 1
        and _is_operator(parts[before], "&&")
        and _silent_setup(line, parts[before - 1])
    ):
        before -= 2
    if before < 0 or not all(
        part is None or _is_operator(part, ";", "\n")
        for part in (parts[before], parts[echo - 1])
    ):
        return None
    step = parts[echo - 2]
    alone = not before or starts[-1] == echo_start
    return step.pos[0] if alone and getattr(step, "kind", None) == "command" else None
