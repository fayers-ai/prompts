"""Fill positional shell variables in a function body from its calls."""

from __future__ import annotations

from functools import partial
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand

_Function = tuple[int, int, str]
_POSITIONAL = re.compile(r"\$(?:(\d)|\{(\d)\})")


def functions(trees: list[object]) -> list[_Function]:
    """Return the shell functions the command defines.

    Returns:
        The start and end position and name of each function.
    """
    import bashlex  # type: ignore[import-untyped]

    found: list[_Function] = []

    class Visitor(bashlex.ast.nodevisitor):  # type: ignore[misc]
        def visitfunction(
            self, node: object, name: object, body: object, parts: list[object]
        ) -> None:
            start, end = node.pos  # type: ignore[attr-defined]
            found.append((start, end, name.word))  # type: ignore[attr-defined]

    for tree in trees:
        Visitor().visit(tree)
    return found


def call_variants(
    words: list[str],
    functions: list[_Function],
    commands: list[ParsedCommand],
    pos: int,
) -> list[list[str]]:
    """Fill `$1`, `$2` in a function body from the calls of that function.

    Returns:
        One word list per call with plain literal words, else the words alone.
    """
    for start, end, name in functions:
        if not start <= pos <= end:
            continue
        calls = [
            c.words
            for c in commands
            if c.name == name and not start <= c.name_end <= end
        ]
        if calls:
            return [
                [
                    _POSITIONAL.sub(
                        partial(_positional, call),
                        word,
                    )
                    for word in words
                ]
                for call in calls
            ]
    return [words]


def _positional(call: list[str], match: re.Match[str]) -> str:
    """Return the call word a `$N` names, else the `$N` itself.

    Returns:
        The plain literal word, else the match text.
    """
    index = int(match[1] or match[2])
    if 1 <= index <= len(call) and not re.search(r"[$`\\'\"*?\[{]", call[index - 1]):
        return call[index - 1]
    return match[0]
