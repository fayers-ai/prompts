"""Parse the repo, write kind and node IDs of `gh` command words."""

from __future__ import annotations

import re
import shutil
import subprocess

from llm_prompts.github.read_cache import cached_read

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
    "...on Organization{login}"
    "...on PullRequestReviewThread{pullRequest{repository{nameWithOwner}}}"
    f"...on ProjectV2View{{project{{{_OWNER_FIELDS}}}}}"
    f"...on ProjectV2Item{{content{{{_REPO_FIELDS}}}project{{{_OWNER_FIELDS}}}}}"
    f"...on ProjectV2FieldCommon{{project{{{_OWNER_FIELDS}}}}}}}}}"
)
_NODE_REPO = (
    ".data.node | .repository.nameWithOwner // .nameWithOwner"
    " // .content.repository.nameWithOwner // .pullRequest.repository.nameWithOwner"
    ' // ((.owner.login // .project.owner.login // .login) | select(.) | "\\(.)/*")'
    " // .__typename"
)
_MUTATION = re.compile(r"\bmutation\b")


def repo(words: list[str]) -> str | None:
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


def command(words: list[str]) -> list[str]:
    """Return the `gh` words after any leading global options.

    Returns:
        The words from the command name on.
    """
    index = 0
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in {"-R", "--repo"} else 1
    return words[index:]


def writes(all_words: list[str]) -> bool:
    """Report whether the `gh` words write an issue, PR, review or comment.

    Returns:
        True for a write.
    """
    words = command(all_words)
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


def checkout_repo(cwd: str) -> str | None:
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


def node_ids(words: list[str]) -> list[str] | None:
    """Return the node IDs that `-f`/`-F` fields of the `gh` words carry.

    Returns:
        The strings shaped like a GitHub node ID in any field value, the query
        included, or None where `--input` or an `@file` value hides a field.
    """
    if any(word.partition("=")[0] == "--input" for word in words):
        return None
    values = field_values(words)
    if any(value.startswith("@") for value in values):
        return None
    return [node_id for value in values for node_id in _NODE_ID.findall(value)]


def field_values(words: list[str]) -> list[str]:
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


def node_repo(node_id: str) -> str | None:
    """Look up the `owner/repo` of the node with the node ID.

    A project, project item without content or project field resolves to
    `owner/*` for the account that owns the project, an organization to `org/*`.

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


def write_repos(words: list[str], cwd: str) -> list[str]:
    """Return the repos a `gh` write aims at.

    A GraphQL mutation aims at the repos of its literal node IDs, else at the
    checkout. Any other write aims at its repo, else at the checkout.

    Returns:
        The repos, or an empty list for a call that is no write or has no repo.
    """
    if not writes(words):
        return []
    if "graphql" in command(words):
        repos = [r for node_id in node_ids(words) or [] if (r := node_repo(node_id))]
        if repos:
            return repos
    found = repo(words) or checkout_repo(cwd)
    return [found] if found else []
