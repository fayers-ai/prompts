"""Block `gh` writes to issues, PRs, reviews and comments outside `work.own_repos`."""

from __future__ import annotations

from functools import partial
from pathlib import Path
import re

from cline_hooks.handlers.commands import extract_commands
from cline_hooks.handlers.search_scope import effective_cwd

from llm_prompts.config.settings import configured, configured_list
from llm_prompts.config.values.repos import is_own
from llm_prompts.guards.shell import gh_calls
from llm_prompts.guards.shell.function_calls import call_variants, functions

_VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)\})")
_NODE_LOOKUP = re.compile(
    r"\$\(gh api /?repos/([\w.-]+/[\w.-]+)/(?:issues|pulls)/\d+"
    r" (?:-q|--jq)[ =](['\"]?)\.node_id\2\)"
)
_MESSAGE = (
    "MUST NOT file or change an issue, PR, review or comment in {repo}: "
    "it is outside `work.own_repos`. "
    "MUST ask the user to say so for that item, "
    "or tell the user what you would file and stop. "
    "MUST NOT retry it with a changed command, a variable or a script: "
    "the guard checks every step of a compound command."
)
_UNRESOLVED_MESSAGE = (
    "MUST NOT run a GraphQL mutation whose target repo the guard cannot resolve. "
    "It could not resolve {unresolved}. "
    "MUST pass each node ID as a literal `-f` field. "
    "That fits every kind of ID, such as an issue (I_), PR (PR_), "
    "review (PRR_) or review thread (PRRT_). "
    "Else set it with `id=$(gh api repos/OWNER/REPO/issues/N --jq .node_id)` first, "
    "using `pulls/N` for a PR. "
    "MUST NOT add `-F owner` or `-F repo` to a mutation that does not declare them: "
    "GitHub rejects it."
)


_Assignment = tuple[int, str, str | None, str | None]


def _known_value(known: dict[str, str], match: re.Match[str]) -> str:
    """Return the plain value of the variable the match names, else the match.

    Returns:
        The value or the matched text.
    """
    return known.get(match[1] or match[2]) or match[0]


def _assignments(trees: list[object]) -> list[_Assignment]:
    """Return the shell variable assignments later commands in the list see.

    Returns:
        The end position, name and value of each assignment, the value None
        where it expands something, and the repo of a node ID that
        `$(gh api repos/OWNER/REPO/issues/N --jq .node_id)` looks up.
    """
    import bashlex  # type: ignore[import-untyped]

    found: list[_Assignment] = []

    class Visitor(bashlex.ast.nodevisitor):  # type: ignore[misc]
        def visitcommand(self, _node: object, parts: list[object]) -> None:
            if any(part.kind != "assignment" for part in parts):  # type: ignore[attr-defined]
                return
            for part in parts:
                name, _, value = part.word.partition("=")  # type: ignore[attr-defined]
                plain = not re.search(r"[$`]", value)
                known = {n: v for _p, n, v, _r in found if v is not None}
                lookup = _NODE_LOOKUP.fullmatch(
                    _VARIABLE.sub(
                        partial(_known_value, known),
                        value,
                    )
                )
                found.append(
                    (
                        part.pos[1],  # type: ignore[attr-defined]
                        name,
                        value if plain else None,
                        lookup[1] if lookup else None,
                    )
                )

    for tree in trees:
        Visitor().visit(tree)
    return sorted(found)


def _expand(words: list[str], assignments: list[_Assignment], end: int) -> list[str]:
    """Replace each `$NAME` the assignments before `end` set to a plain value.

    Returns:
        The words with those variables expanded.
    """
    values = {name: value for pos, name, value, _repo in assignments if pos <= end}
    return [
        _VARIABLE.sub(lambda match: values.get(match[1] or match[2]) or match[0], word)
        for word in words
    ]


_LOOP_VALUES = 3
_Loop = tuple[int, int, str, list[str]]


def _loops(trees: list[object]) -> list[_Loop]:
    """Return the `for` loops that walk a list of plain literal words.

    Returns:
        The start and end position, variable name and values of each loop.
    """
    import bashlex

    found: list[_Loop] = []

    class Visitor(bashlex.ast.nodevisitor):  # type: ignore[misc]
        def visitfor(self, node: object, parts: list[object]) -> None:
            name = parts[1].word  # type: ignore[attr-defined]
            values: list[str] = []
            for part in parts[_LOOP_VALUES:]:
                if part.kind == "reservedword":  # type: ignore[attr-defined]
                    break
                values.append(part.word)  # type: ignore[attr-defined]
            if values and not any(re.search(r"[$`\\'\"*?\[{]", v) for v in values):
                start, end = node.pos  # type: ignore[attr-defined]
                found.append((start, end, name, values))

    for tree in trees:
        Visitor().visit(tree)
    return found


def _loop_variants(words: list[str], loops: list[_Loop], pos: int) -> list[list[str]]:
    """Expand the `for` variables of the loops around `pos` over their values.

    Returns:
        One word list per combination of loop values.
    """
    variants = [words]
    for start, end, name, values in loops:
        if not start <= pos <= end:
            continue
        variants = [
            [re.sub(rf"\$(?:{name}\b|\{{{name}\}})", value, word) for word in variant]
            for variant in variants
            for value in values
        ]
    return variants


def _own(repo: str) -> bool:
    """Report whether a `work.own_repos` pattern matches the repo.

    Returns:
        True for an own repo.
    """
    return is_own(repo, configured_list("work.own_repos"))


def _graphql_block(
    words: list[str], assignments: list[_Assignment], name_end: int
) -> str | None:
    """Return a block for a GraphQL mutation outside `work.own_repos`, else None.

    Returns:
        The block message.
    """
    node_ids = gh_calls.node_ids(words)
    referenced = {
        name for word in words for match in _VARIABLE.findall(word) for name in match
    }
    repos = [gh_calls.node_repo(node_id) for node_id in node_ids or []] + [
        repo
        for pos, name, _value, repo in assignments
        if pos <= name_end and repo and name in referenced
    ]
    looked_up = {
        name for pos, name, _v, repo in assignments if repo and pos <= name_end
    }
    if node_ids is None or None in repos or not any(repos):
        names = [
            f"`${name}`"
            for name in dict.fromkeys(
                name
                for value in gh_calls.field_values(words)
                if "{" not in value
                for match in _VARIABLE.findall(value)
                for name in match
                if name and name not in looked_up
            )
        ]
        names += [
            f"`{node_id}`"
            for node_id in node_ids or []
            if gh_calls.node_repo(node_id) is None
        ]
        hidden = "a node ID in an `--input` or `@file` field"
        unresolved = ", ".join(names) or (
            hidden if node_ids is None else "a target node ID in the call"
        )
        return _UNRESOLVED_MESSAGE.format(unresolved=unresolved)
    foreign = next((repo for repo in repos if repo and not _own(repo)), None)
    return _MESSAGE.format(repo=foreign) if foreign else None


def external_repo_block(command: str, root: str = "") -> str | None:
    """Return a block for a `gh` write aimed outside `work.own_repos`, else None.

    A write with no repo in its words aims at the checkout it runs in.
    A GraphQL mutation passes only where it carries node IDs in `-f`/`-F`
    fields, each ID resolves by a read query, and each repo among them is own.

    Returns:
        The block message.
    """
    import bashlex
    import bashlex.errors  # type: ignore[import-untyped]

    if not configured("work.own_repos_guard") or not configured_list("work.own_repos"):
        return None
    try:
        trees = bashlex.parse(command)
        commands = extract_commands(trees)
    except (bashlex.errors.ParsingError, NotImplementedError):
        return None
    assignments = _assignments(trees)
    loops = _loops(trees)
    defined = functions(trees)
    for index, cmd in enumerate(commands):
        words = _expand(cmd.words, assignments, cmd.name_end)
        if cmd.name != "gh" or not gh_calls.writes(words):
            continue
        if "graphql" in gh_calls.command(words):
            for variant in (
                v
                for looped in _loop_variants(words, loops, cmd.name_end)
                for v in call_variants(looped, defined, commands, cmd.name_end)
            ):
                if block := _graphql_block(variant, assignments, cmd.name_end):
                    return block
            continue
        repo = gh_calls.repo(words) or gh_calls.checkout_repo(
            effective_cwd(commands, index, root or str(Path.cwd()))
        )
        if not repo:
            return _MESSAGE.format(repo="an unresolved repo")
        if not _own(repo):
            return _MESSAGE.format(repo=repo)
    return None
