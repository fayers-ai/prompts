"""Parsing a shell line into bashlex nodes, heredoc bodies included."""

from __future__ import annotations

from pathlib import Path
import re
from typing import TYPE_CHECKING, Any, cast

from cline_hooks.handlers.commands import (
    CommandRule,
    ParsedCommand,
    extract_commands,
    matches_rule,
    parse_command,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

HEREDOC_BODY = re.compile(
    r"(?P<op><<(?P<dash>-)?\s*(?P<escape>\\?)(?P<quote>['\"]?)(?P<word>\w+)(?P=quote))"
    r"(?P<rest>[^\n]*\n).*?^(?(dash)\t*)(?P=word)$",
    re.DOTALL | re.MULTILINE,
)


def shell_nodes(line: str) -> list[Any] | None:
    """Return the bashlex nodes of a shell line, or None where it does not parse. A line using syntax bashlex does not support, such as `$((...))` or `time`, is split on its operators.

    Where the line does not parse as it is, the literal body of each heredoc whose delimiter is quoted is left out, and the result counts only where each such delimiter ends its word and starts a heredoc redirect, and the rest of its line holds no quote, backtick, `$(` or line continuation.
    """
    import bashlex  # type: ignore[import-untyped]
    import bashlex.ast  # type: ignore[import-untyped]
    import bashlex.errors  # type: ignore[import-untyped]

    try:
        return cast("list[Any]", bashlex.parse(line))
    except NotImplementedError:
        return parse_command(line)
    except (bashlex.errors.ParsingError, IndexError):
        pass
    text, rewritten, end = "", set(), 0
    for m in HEREDOC_BODY.finditer(line):
        if m["escape"] or m["quote"]:
            if not re.match(r"[\s;&|<>()]", m["rest"]) or re.search(
                r"['\"`]|\$\(|\\\n", m["rest"]
            ):
                return None
            text += line[end : m.start()]
            rewritten.add(len(text))
            text += f"<<{m['word']}{m['rest']}{m['word']}"
            end = m.end()
    try:
        nodes = bashlex.parse(text + line[end:]) if rewritten else None
    except (bashlex.errors.ParsingError, IndexError, NotImplementedError):
        return None
    redirects: set[int] = set()

    class Collect(bashlex.ast.nodevisitor):  # type: ignore[misc]
        def visitnode(self, n: Any) -> None:
            if n.kind == "redirect" and n.type == "<<":
                redirects.add(n.pos[0])

    for node in nodes or []:
        Collect().visit(node)
    return cast("list[Any]", nodes) if nodes and rewritten <= redirects else None


_STEP_LIMIT = 150
_URL_CREDENTIALS = re.compile(r"(://)[^/\s@]+@")


def _walk(node: Any) -> Iterator[Any]:
    """Yield a bashlex node and every node under it."""
    if not hasattr(node, "kind"):
        return
    yield node
    for name in ("parts", "list", "cmds", "thencmds", "elsecmds", "pipe"):
        children = getattr(node, name, None)
        if isinstance(children, list):
            for child in children:
                yield from _walk(child)


def command_steps(line: str) -> list[tuple[ParsedCommand, str]]:
    """Return each command of the shell line with its text as typed, or none where the line has no command.

    The text is sliced from the line by node position, so quoting and redirects stay.
    """
    nodes = shell_nodes(line)
    exact = nodes is not None
    if nodes is None:
        nodes = parse_command(line)
    parsed = extract_commands(nodes)
    walked = [
        node
        for root in nodes
        for node in _walk(root)
        if getattr(node, "kind", None) == "command"
        and any(
            getattr(part, "kind", None) == "word" and Path(part.word).name
            for part in node.parts
        )
    ]
    steps = []
    for index, cmd in enumerate(parsed):
        text = ""
        if exact and len(walked) == len(parsed):
            start, end = walked[index].pos
            text = line[start:end].strip()
        if not text.startswith(cmd.typed_name):
            text = " ".join([cmd.typed_name or cmd.name, *cmd.words])
        steps.append((cmd, text))
    return steps


def blocked_prefix(step: str | None, steps: int) -> str:
    """Return the first-line text of a block: the blocked step, and that nothing ran."""
    text = _URL_CREDENTIALS.sub(
        r"\1***@",
        " \\n ".join(
            line.strip() for line in (step or "").splitlines() if line.strip()
        ),
    )
    if len(text) > _STEP_LIMIT:
        text = text[: _STEP_LIMIT - 3] + "..."
    head = f"Blocked step: `{text}`. " if text else "Blocked. "
    tail = " No other step ran either: run them again." if steps > 1 else ""
    return f"{head}Nothing ran.{tail} "


def rule_block(line: str, rules: list[CommandRule]) -> str | None:
    """Return the block text for the first step of the shell line that breaks a rule, else None."""
    steps = command_steps(line)
    commands = [cmd for cmd, _ in steps]
    for cmd, text in steps:
        for rule in rules:
            if matches_rule(cmd, rule, commands):
                return blocked_prefix(text, len(steps)) + rule.message
    return None
