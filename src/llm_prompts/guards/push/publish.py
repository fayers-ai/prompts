"""Block a gh call that publishes a user-listed internal name to a public repo."""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import TYPE_CHECKING

from cline_hooks.handlers.search_scope import effective_cwd

from .names import PUBLIC_HOSTS, host, listed_names, matched, name_pattern

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand

GIT = shutil.which("git") or "git"
GITHUB = "github.com"
_STDIN = "-"
_REPO, _FILE, _FIELD, _METHOD = "repo", "file", "field", "method"
_PUBLISH = frozenset(
    {
        ("issue", "create"),
        ("issue", "edit"),
        ("issue", "comment"),
        ("pr", "create"),
        ("pr", "edit"),
        ("pr", "comment"),
        ("pr", "review"),
        ("release", "create"),
    }
)
_GH_FLAGS = {
    "R": _REPO,
    "repo": _REPO,
    "F": _FILE,
    "body-file": _FILE,
    "notes-file": _FILE,
}
_API_FLAGS = {
    "hostname": _REPO,
    "X": _METHOD,
    "method": _METHOD,
    "f": _FIELD,
    "raw-field": _FIELD,
    "F": _FIELD,
    "field": _FIELD,
    "input": _FILE,
}
_API_TARGET = re.compile(r"(?:^|/)(?:issues|pulls|comments)(?:/|$)")
_WRITES = frozenset({"POST", "PATCH"})


def _api_writes(words: list[str], flags: list[tuple[str, str]]) -> bool:
    """Return whether a `gh api` call posts or patches an issue, pull or comment.

    The method is the last `-X` or `--method`, else POST where a field or
    input is given, as gh picks it.
    """
    methods = [value.upper() for kind, value in flags if kind == _METHOD]
    sends = any(kind in {_FIELD, _FILE} for kind, _ in flags)
    method = methods[-1] if methods else "POST" if sends else "GET"
    targets = any(_API_TARGET.search(word) for word in words if word[:1] != "-")
    return targets and method in _WRITES


def _repo_host(flags: list[tuple[str, str]], cwd: str, *, api: bool) -> str:
    """Return the host of the repo a gh call writes to.

    That is the host in its `--repo` or `--hostname`, else github.com for
    `gh api`, else the host of the cwd's `origin`.
    """
    named = [value for kind, value in flags if kind == _REPO]
    if not named:
        if api:
            return GITHUB
        origin = subprocess.run(
            [GIT, "-C", cwd, "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=False,
        )
        return host(origin.stdout.strip())
    if "://" in named[-1] or "@" in named[-1]:
        return host(named[-1])
    repo = named[-1].lower()
    return GITHUB if repo.count("/") == 1 else repo.partition("/")[0]


def _paths(flags: list[tuple[str, str]]) -> list[str]:
    """Return the files a gh call reads its text from, skipping stdin."""
    paths: list[str] = []
    for kind, value in flags:
        field = value.partition("=")[2]
        if kind == _FILE:
            paths.append(value)
        elif kind == _FIELD and field.startswith("@"):
            paths.append(field[1:])
    return [path for path in paths if path not in {"", _STDIN}]


def publish_block(
    command: str, commands: list[ParsedCommand], index: int, root: str
) -> str | None:
    """Return a block where a gh call sends a listed name to a public repo, else None.

    The scanned text is every word of the call, each heredoc in the shell
    line, and each file it reads text from. Text gh reads from stdin is seen
    only as a heredoc.
    """
    from llm_prompts.guards.artifact_text import (
        _file_text,
        _flag_values,
        _heredoc_bodies,
    )

    words = commands[index].words
    api = words[:1] == ["api"]
    flags = _flag_values(words, _API_FLAGS if api else _GH_FLAGS)
    publishes = _api_writes(words, flags) if api else tuple(words[:2]) in _PUBLISH
    if commands[index].name != "gh" or not publishes:
        return None
    names = listed_names()
    cwd = effective_cwd(commands, index, root)
    if not names or _repo_host(flags, cwd, api=api) not in PUBLIC_HOSTS:
        return None
    files = (_file_text(cwd, path) for path in _paths(flags))
    texts = [*words, *_heredoc_bodies(command), *files]
    found = name_pattern(names).search("\n".join(texts))
    if not found:
        return None
    name, path = matched(names, found)
    return (
        f"MUST NOT publish to a public GitHub repo: the gh call's text contains"
        f" `{name}`, a name listed in {path}. Remove it, then run the call again."
    )
