"""Block `gh` writes to issues, PRs, reviews and comments outside `work.own_repos`."""

from __future__ import annotations

from functools import partial
from pathlib import Path
import re
import shutil
import subprocess

from cline_hooks.handlers.commands import extract_commands
from cline_hooks.handlers.search_scope import effective_cwd

from llm_prompts.config.settings import configured, configured_list
from llm_prompts.config.values.repos import is_own
from llm_prompts.github.read_cache import cached_read
from llm_prompts.guards.shell.function_calls import call_variants, functions

_WRITES = {
    "create",
    "comment",
    "review",
    "edit",
    "close",
    "reopen",
    "merge",
    "delete",
    "lock",
    "unlock",
    "pin",
    "unpin",
    "transfer",
    "develop",
    "ready",
    "revert",
    "update-branch",
}
_FIELD_FLAGS = {"-f", "-F", "--field", "--raw-field", "--input"}
_REPO_FLAG = re.compile(r"(?:--repo=|-R=?)(.+)")
_REPO_PATH = re.compile(
    r"(?:https?://[^/]+/(?:api/v3/)?|/)?repos/([\w.-]+/[\w.-]+)(?:/|$)"
)
_REPO_URL = re.compile(r"https?://([\w.-]+)/([\w.-]+/[\w.-]+)(?:/|$)")
_REMOTE_URL = re.compile(
    r"(?:\w+://)?(?:[^@/]+@)?([\w.-]+)[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?"
)
_HOST_FLAG = re.compile(r"--hostname=(.+)")
_NODE_ID = re.compile(r"\b[A-Za-z]{1,6}_[\w-]{8,}")
_REPO_FIELDS = (
    "...on Issue{repository{nameWithOwner}}...on PullRequest{repository{nameWithOwner}}"
)
_OWNER_FIELDS = "owner{...on Organization{login}...on User{login}}"
# A node ID names the same issue or PR for good, so its repo is kept a day.
_NODE_TTL = 86400
_NODE_QUERY = (
    f"query($i:ID!){{node(id:$i){{__typename {_REPO_FIELDS}"
    f"...on Repository{{nameWithOwner}}...on ProjectV2{{{_OWNER_FIELDS}}}"
    "...on PullRequestReviewThread{pullRequest{repository{nameWithOwner}}}"
    f"...on ProjectV2View{{project{{{_OWNER_FIELDS}}}}}"
    f"...on ProjectV2Item{{content{{{_REPO_FIELDS}}}project{{{_OWNER_FIELDS}}}}}"
    f"...on ProjectV2FieldCommon{{project{{{_OWNER_FIELDS}}}}}}}}}"
)
_NODE_REPO = (
    ".data.node | .repository.nameWithOwner // .nameWithOwner"
    " // .content.repository.nameWithOwner // .pullRequest.repository.nameWithOwner"
    ' // ((.owner.login // .project.owner.login) | select(.) | "\\(.)/*")'
    " // .__typename"
)
_MUTATION = re.compile(r"\bmutation\b")
_VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)\})")
_NODE_LOOKUP = re.compile(
    r"\$\(gh api /?repos/([\w.-]+/[\w.-]+)/(?:issues|pulls)/\d+"
    r" (?:-q|--jq)[ =](['\"]?)\.node_id\2\)"
)
_MESSAGE = (
    "MUST NOT file or change an issue, PR, review or comment in {repo}: "
    "it is outside `work.own_repos`. "
    "MUST ask the user to say so for that item, "
    "or tell the user what you would file and stop."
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


def _repo(words: list[str]) -> str | None:
    """Return the `owner/repo` the `gh` words aim at, else None.

    Returns:
        The repo, with its host where the words give one.
    """
    host = ""
    for index, word in enumerate(words):
        if word == "--hostname" and index + 1 < len(words):
            host = words[index + 1]
        elif match := _HOST_FLAG.fullmatch(word):
            host = match[1]
    for index, word in enumerate(words):
        if word in {"-R", "--repo"} and index + 1 < len(words):
            return words[index + 1]
        if match := _REPO_FLAG.fullmatch(word):
            return match[1]
        if match := _REPO_URL.match(word):
            return f"{match[1]}/{match[2]}"
        if match := _REPO_PATH.match(word):
            return f"{host}/{match[1]}" if host else match[1]
    return None


def _command(words: list[str]) -> list[str]:
    """Return the `gh` words after any leading global options.

    Returns:
        The words from the command name on.
    """
    index = 0
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in {"-R", "--repo"} else 1
    return words[index:]


def _writes(all_words: list[str]) -> bool:
    """Report whether the `gh` words write an issue, PR, review or comment.

    Returns:
        True for a write.
    """
    words = _command(all_words)
    if words[:1] in (["issue"], ["pr"]):
        return words[1:2] != [] and words[1] in _WRITES
    if words[:1] != ["api"]:
        return False
    if "graphql" in words:
        return any(_MUTATION.search(word) for word in words)
    for index, word in enumerate(words):
        method = (
            words[index + 1]
            if word in {"-X", "--method"} and index + 1 < len(words)
            else word.partition("=")[2]
            if word.startswith("--method=")
            else word[2:]
            if word.startswith("-X")
            else ""
        )
        if method:
            return method.upper() not in {"GET", "HEAD"}
    return any(word in _FIELD_FLAGS for word in words)


def _checkout_repo(cwd: str) -> str | None:
    """Return the `owner/repo` of the checkout's `origin`.

    Returns:
        The repo, with its host unless it is github.com, or None.
    """
    git = ["git", "-C", cwd]
    try:
        url = subprocess.run(
            [*git, "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    match = _REMOTE_URL.fullmatch(url)
    if not match:
        return None
    host, repo = match.groups()
    return repo if host == "github.com" else f"{host}/{repo}"


def _node_ids(words: list[str]) -> list[str] | None:
    """Return the node IDs that `-f`/`-F` fields of the `gh` words carry.

    Returns:
        The strings shaped like a GitHub node ID in any field value, the query
        included, or None where `--input` or an `@file` value hides a field.
    """
    if any(word.partition("=")[0] == "--input" for word in words):
        return None
    values = _field_values(words)
    if any(value.startswith("@") for value in values):
        return None
    return [node_id for value in values for node_id in _NODE_ID.findall(value)]


def _field_values(words: list[str]) -> list[str]:
    """Return the values of the `-f`/`-F` fields, as `name=value` or attached.

    Returns:
        The part after `name=` of each field, in the separate-word and the
        attached form such as `-fname=value` or `--field=name=value`.
    """
    values = []
    for index, word in enumerate(words):
        if word in {"-f", "-F", "--field", "--raw-field"}:
            if index + 1 < len(words):
                values.append(words[index + 1].partition("=")[2])
        elif word.startswith(("--field=", "--raw-field=")):
            values.append(word.partition("=")[2].partition("=")[2])
        elif word.startswith(("-f", "-F")) and not word.startswith("--"):
            values.append(word[2:].partition("=")[2])
    return values


def _node_repo(node_id: str) -> str | None:
    """Look up the `owner/repo` of the node with the node ID.

    A project, project item without content or project field resolves to
    `owner/*` for the account that owns the project.

    Returns:
        The repo, "" for a node with no repo (such as a status), or None
        where GitHub does not resolve the node.
    """

    def fetch() -> str | None:
        # One retry: a single failed call must not block a mutation.
        return _gh_node(node_id) or _gh_node(node_id)

    def _gh_node(node_id: str) -> str | None:
        try:
            out = subprocess.run(
                [
                    shutil.which("gh") or "gh",
                    "api",
                    "graphql",
                    "-f",
                    f"query={_NODE_QUERY}",
                    "-f",
                    f"i={node_id}",
                    "--jq",
                    _NODE_REPO,
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
        return out if re.fullmatch(r"[\w.-]+/(?:[\w.-]+|\*)|\w+", out) else None

    out = cached_read(_NODE_QUERY, {"i": node_id}, _NODE_TTL, fetch)
    if out is None:
        return None
    return out if "/" in out else ""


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
    node_ids = _node_ids(words)
    referenced = {
        name for word in words for match in _VARIABLE.findall(word) for name in match
    }
    repos = [_node_repo(node_id) for node_id in node_ids or []] + [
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
                for value in _field_values(words)
                if "{" not in value
                for match in _VARIABLE.findall(value)
                for name in match
                if name and name not in looked_up
            )
        ]
        names += [
            f"`{node_id}`" for node_id in node_ids or [] if _node_repo(node_id) is None
        ]
        unresolved = ", ".join(names) or "a node ID in an `--input` or `@file` field"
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

    if not configured("work.own_repos_guard"):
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
        if cmd.name != "gh" or not _writes(words):
            continue
        if "graphql" in _command(words):
            for variant in (
                v
                for looped in _loop_variants(words, loops, cmd.name_end)
                for v in call_variants(looped, defined, commands, cmd.name_end)
            ):
                if block := _graphql_block(variant, assignments, cmd.name_end):
                    return block
            continue
        repo = _repo(words) or _checkout_repo(
            effective_cwd(commands, index, root or str(Path.cwd()))
        )
        if not repo:
            return _MESSAGE.format(repo="an unresolved repo")
        if not _own(repo):
            return _MESSAGE.format(repo=repo)
    return None
