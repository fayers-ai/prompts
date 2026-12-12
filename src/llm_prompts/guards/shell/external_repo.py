"""Block `gh` writes to issues, PRs, reviews and comments outside `work.own_repos`."""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
import re
import subprocess

from cline_hooks.handlers.commands import extract_commands
from cline_hooks.handlers.search_scope import effective_cwd

from llm_prompts.config.settings import configured, configured_list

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
_MUTATION = re.compile(r"\bmutation\b")
_MESSAGE = (
    "MUST NOT file or change an issue, PR, review or comment in {repo}: "
    "it is outside `work.own_repos`. "
    "MUST ask the user to say so for that item, "
    "or tell the user what you would file and stop."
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


def _own(repo: str) -> bool:
    """Report whether a `work.own_repos` pattern matches the repo.

    Returns:
        True for an own repo.
    """
    forms = {repo}
    if repo.count("/") == 1:
        forms |= {
            f"github.com/{repo}",
            f"https://github.com/{repo}",
            f"git@github.com:{repo}",
        }
    else:
        forms.add(f"https://{repo}")
    return any(
        fnmatchcase(form, pattern)
        for pattern in configured_list("work.own_repos")
        for form in forms
    )


def external_repo_block(command: str, root: str = "") -> str | None:
    """Return a block for a `gh` write aimed outside `work.own_repos`, else None.

    A write with no repo in its words aims at the checkout it runs in.
    A GraphQL mutation names no repo, so it is always blocked.

    Returns:
        The block message.
    """
    import bashlex  # type: ignore[import-untyped]
    import bashlex.errors  # type: ignore[import-untyped]

    if not configured("work.own_repos_guard"):
        return None
    try:
        commands = extract_commands(bashlex.parse(command))
    except (bashlex.errors.ParsingError, NotImplementedError):
        return None
    for index, cmd in enumerate(commands):
        if cmd.name != "gh" or not _writes(cmd.words):
            continue
        if "graphql" in _command(cmd.words):
            return _MESSAGE.format(repo="the target of a GraphQL mutation")
        repo = _repo(cmd.words) or _checkout_repo(
            effective_cwd(commands, index, root or str(Path.cwd()))
        )
        if not repo:
            return _MESSAGE.format(repo="an unresolved repo")
        if not _own(repo):
            return _MESSAGE.format(repo=repo)
    return None
