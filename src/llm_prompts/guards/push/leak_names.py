"""Block a push that sends a user-listed internal name to a public remote."""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

from llm_prompts.guards.git_directory import subcommand_at

from .names import (
    NamesFileError,
    host,
    listed_names,
    matched,
    name_pattern,
    public_hosts,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    import re


def _git() -> str:
    """Return the git on the current PATH, read per call."""
    return shutil.which("git") or "git"


_VALUE_OPTIONS = ("-o", "--push-option", "--receive-pack", "--exec")
_BULK_OPTIONS = {
    "--all": "--branches",
    "--branches": "--branches",
    "--mirror": "--all",
    "--tags": "--tags",
}
_HEADERS = ("log", "--format=%an <%ae>%n%cn <%ce>%n%B")
_DIFFS = ("log", "-p", "-m", "--summary", "--format=")
_NEW_PATHS = (" create mode ", " rename ", " copy ")


def _added(line: str) -> bool:
    """Return whether a diff line adds text or a path, not old text or a header."""
    return line.startswith(("+", *_NEW_PATHS)) and not line.startswith("+++ ")


def _lines(toplevel: Path, *args: str) -> list[str]:
    """Return a git command's output lines, or none where it fails."""
    result = subprocess.run(
        [_git(), "-C", str(toplevel), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.splitlines() if result.returncode == 0 else []


def _parse(
    words: list[str], default: str
) -> tuple[str, list[str], list[str], list[str]] | None:
    """Return a push's remote, refspecs, bulk and extra revisions, or None for a delete.

    Bulk revisions replace the default refspecs, and extra ones add to them.
    """
    positional: list[str] = []
    bulk: list[str] = []
    extra: list[str] = []
    repo = default
    args = iter(words[subcommand_at(words) + 1 :])
    for word in args:
        if word in {"-d", "--delete"}:
            return None
        if word == "--repo":
            repo = next(args, repo)
        elif word.startswith("--repo="):
            repo = word.partition("=")[2]
        elif word in _VALUE_OPTIONS:
            next(args, "")
        elif word in _BULK_OPTIONS:
            bulk.append(_BULK_OPTIONS[word])
        elif word == "--follow-tags":
            extra.append("--tags")
        elif not word.startswith("-"):
            positional.append(word)
    return (positional[0] if positional else repo), positional[1:], bulk, extra


def _revisions(
    toplevel: Path, remote: str, refspecs: list[str], bulk: list[str], extra: list[str]
) -> list[str]:
    """Return the revisions a push sends, with every branch or tag for a pattern.

    shortcut: a matching or wildcard refspec scans every branch, and a
    destination with no tracking refs scans all history, upgrade when that
    over-scan blocks a clean push.
    """
    revisions = [*bulk, *extra]
    if not refspecs and not bulk:
        refspecs = _lines(toplevel, "config", "--get-all", f"remote.{remote}.push")
    if not refspecs and not bulk:
        matching = _lines(toplevel, "config", "push.default") == ["matching"]
        refspecs = [":" if matching else "HEAD"]
    specs = iter(refspecs)
    for spec in specs:
        refspec = f"refs/tags/{next(specs, '')}" if spec == "tag" else spec
        source = refspec.removeprefix("+").partition(":")[0]
        if refspec.removeprefix("+") == ":":
            revisions.append("--branches")
        elif "*" in source:
            revisions += ["--branches", "--tags"]
        elif source:
            revisions.append(source)
    return revisions


def _destination(toplevel: Path, remote: str) -> tuple[list[str], list[str]]:
    """Return the push URLs of ``remote`` and the refs that hold what it already has.

    The fetch-tracking refs describe the destination only for a named remote
    whose push URLs, after `pushInsteadOf`, match its fetch URLs.
    """
    if remote not in _lines(toplevel, "remote"):
        rewritten = _push_instead_of(toplevel, remote)
        fetch_urls = _lines(toplevel, "ls-remote", "--get-url", remote)
        return [rewritten] if rewritten else fetch_urls or [remote], []
    urls = _lines(toplevel, "remote", "get-url", "--push", "--all", remote)
    fetch_urls = _lines(toplevel, "remote", "get-url", "--all", remote)
    return urls, [f"--remotes={remote}"] if urls == fetch_urls else []


def _push_instead_of(toplevel: Path, url: str) -> str:
    """Return ``url`` rewritten by its longest `pushInsteadOf` prefix, else ''."""
    rules = _lines(toplevel, "config", "--get-regexp", r"^url\..*\.pushinsteadof$")
    matches = [
        (prefix, key.removeprefix("url.").rpartition(".")[0])
        for key, _, prefix in (rule.partition(" ") for rule in rules)
        if url.startswith(prefix)
    ]
    if not matches:
        return ""
    prefix, base = max(matches, key=lambda match: len(match[0]))
    return base + url.removeprefix(prefix)


def _first_match(
    toplevel: Path,
    args: list[str],
    pattern: re.Pattern[str],
    scanned: Callable[[str], bool] = bool,
) -> re.Match[str] | None:
    """Return the first match of ``pattern`` in the ``scanned`` lines git streams.

    Raises:
        CalledProcessError: where git fails before a match.
    """
    with subprocess.Popen(
        [_git(), "-C", str(toplevel), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        for raw in process.stdout or ():
            line = raw.decode("utf-8", "replace")
            if scanned(line) and (found := pattern.search(line)):
                process.kill()
                return found
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, args)
    return None


def leak_block(toplevel: Path, words: list[str], default_remote: str) -> str | None:
    """Return a block where a push to a public remote sends a listed name, else None.

    ``words`` are the push command's words, and ``default_remote`` the remote
    git picks where they name none. The outgoing commits are the pushed
    revisions not on a ref that holds what the destination has. A name in their
    added diff or merge diff lines, new file paths, message or author matches
    case-blind as a whole word, as `rg -iwF` does. Removed and context lines do
    not match.
    """
    try:
        names = listed_names()
    except NamesFileError as error:
        return str(error)
    push = _parse(words, default_remote)
    if not names or push is None:
        return None
    remote = push[0]
    urls, present = _destination(toplevel, remote)
    hosts = {host(url) for url in urls}
    public = public_hosts()
    if not hosts & public:
        return None
    label = f"`{remote}`" if present or remote in _lines(toplevel, "remote") else ""
    label = label or f"at {', '.join(sorted(hosts & public))}"
    revisions = _revisions(toplevel, *push)
    pattern = name_pattern(names)
    try:
        outgoing = [*revisions, "--not", *present, "--"]
        found = _first_match(toplevel, [*_HEADERS, *outgoing], pattern) or _first_match(
            toplevel, [*_DIFFS, *outgoing], pattern, _added
        )
    except subprocess.CalledProcessError:
        return (
            f"MUST NOT push to the public remote {label}: git could not list the"
            " outgoing commits to scan them for the listed names."
            " Push an explicit refspec of an existing ref, such as"
            " `git push <remote> HEAD:<branch>`."
        )
    if not found:
        return None
    name, path = matched(names, found)
    return (
        f"MUST NOT push to the public remote {label}: the outgoing commits contain"
        f" `{name}`, a name listed in {path}. Remove it from the diff, commit messages"
        " and author details, then push again."
    )
