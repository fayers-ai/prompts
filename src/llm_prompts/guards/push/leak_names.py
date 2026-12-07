"""Block a push that sends a user-listed internal name to a public remote."""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from llm_prompts import home
from llm_prompts.guards.git_directory import subcommand_at

if TYPE_CHECKING:
    from pathlib import Path

PUBLIC_HOSTS = frozenset({"github.com", "gitlab.com", "bitbucket.org"})
NAMES_FILE = "internal-names.txt"
SOURCES_FILE = "internal-sources.txt"
GIT = shutil.which("git") or "git"
_VALUE_OPTIONS = ("-o", "--push-option", "--receive-pack", "--exec")
_BULK_OPTIONS = {
    "--all": "--branches",
    "--branches": "--branches",
    "--mirror": "--all",
    "--tags": "--tags",
}
_LOG = ("log", "-p", "-m", "--format=%an <%ae>%n%cn <%ce>%n%B")


def _names(path: Path) -> list[str]:
    """Return the names in ``path``, one per line, skipping blanks and `#` comments."""
    if not path.is_file():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def internal_names() -> list[str]:
    """Return the internal names from the user's, each overlay's and install's lists."""
    from llm_prompts import install

    discover = install._discover_overlay_paths  # ruff: ignore[private-member-access]
    overlays = discover(quiet=True)
    files = [
        home.config_dir() / NAMES_FILE,
        *(overlay / NAMES_FILE for overlay in overlays),
        home.config_dir() / SOURCES_FILE,
    ]
    return list(dict.fromkeys(name for file in files for name in _names(file)))


def name_pattern(names: list[str]) -> re.Pattern[str]:
    """Return a pattern matching any of ``names`` case-blind as a whole word."""
    groups = (f"(?P<n{index}>{re.escape(name)})" for index, name in enumerate(names))
    return re.compile(rf"(?<!\w)(?:{'|'.join(groups)})(?!\w)", re.IGNORECASE)


def matched_name(names: list[str], found: re.Match[str]) -> str:
    """Return the name in ``names`` that ``found`` matched."""
    return names[int((found.lastgroup or "n0")[1:])]


def _lines(toplevel: Path, *args: str) -> list[str]:
    """Return a git command's output lines, or none where it fails."""
    result = subprocess.run(
        [GIT, "-C", str(toplevel), *args], capture_output=True, text=True, check=False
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


def _host(url: str) -> str:
    """Return the lowercased host of a git URL, or an empty string for a local path."""
    if "://" in url:
        return urlsplit(url).hostname or ""
    head, colon, _ = url.partition(":")
    return head.rpartition("@")[2].lower() if colon and "/" not in head else ""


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
    toplevel: Path, args: list[str], pattern: re.Pattern[str]
) -> re.Match[str] | None:
    """Return the first match of ``pattern`` in a git command's streamed output.

    Raises:
        CalledProcessError: where git fails before a match.
    """
    with subprocess.Popen(
        [GIT, "-C", str(toplevel), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        for line in process.stdout or ():
            if found := pattern.search(line.decode("utf-8", "replace")):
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
    diff, merge diff, message or author matches case-blind as a whole word, as
    `rg -iwF` does.
    """
    names = internal_names()
    push = _parse(words, default_remote)
    if not names or push is None:
        return None
    remote = push[0]
    urls, present = _destination(toplevel, remote)
    hosts = {_host(url) for url in urls}
    if not hosts & PUBLIC_HOSTS:
        return None
    label = f"`{remote}`" if present or remote in _lines(toplevel, "remote") else ""
    label = label or f"at {', '.join(sorted(hosts & PUBLIC_HOSTS))}"
    revisions = _revisions(toplevel, *push)
    pattern = name_pattern(names)
    try:
        found = _first_match(
            toplevel, [*_LOG, *revisions, "--not", *present, "--"], pattern
        )
    except subprocess.CalledProcessError:
        return (
            f"MUST NOT push to the public remote {label}: git could not list the"
            " outgoing commits to scan them for the listed internal names."
            " Push an explicit refspec of an existing ref, such as"
            " `git push <remote> HEAD:<branch>`."
        )
    if not found:
        return None
    return (
        f"MUST NOT push to the public remote {label}: the outgoing commits contain"
        f" `{matched_name(names, found)}`, a listed internal name. Remove it from"
        " the diff, commit messages and author details, then push again."
    )
