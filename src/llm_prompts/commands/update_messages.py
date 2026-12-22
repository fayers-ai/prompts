"""Messages about source changes an update brings."""

from __future__ import annotations

from llm_prompts.common.cli.display_name import display_name

import hashlib
import json
import subprocess
from typing import TYPE_CHECKING, Any, Self

from llm_prompts.git.network import run_with_retries, stderr_text
from llm_prompts.github import api as github_api
from llm_prompts.tools.setup import (
    CHECK_ATTEMPTS,
    CHECK_TIMEOUT,
    GIT_TIMEOUT,
    SHIPPED_PATHS,
    _commit_subjects_between,
    _extract_git_url,
    _format_update_message,
    release_notes,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

from llm_prompts import cli

from .constants import _URL_CREDENTIALS
from .targets import _changelog_url

_GIT_SOURCE_NOTE = "its source is a git URL. The next update moves it to a clone."


def _remote_source_messages(name: str, source: str) -> list[str]:
    """Return the note that the next update moves a git source to a clone, or nothing for any other source."""
    if _extract_git_url(source) is None:
        return []
    return [f"[{display_name(name)}] {_GIT_SOURCE_NOTE}"]


def _source_identity(entry: dict[str, Any], kind: str = "tool") -> list[str]:
    """Return a tool or plugin entry's name, source URL digest, ref and kind."""
    source = str(entry.get("source", ""))
    return [
        str(entry.get("name", "")),
        hashlib.sha256(source.encode()).hexdigest(),
        str(entry.get("ref", "")),
        kind,
    ]


def _fingerprint_versions(fingerprint: str) -> dict[tuple[str, ...], str]:
    """Map each source identity in an installed-version fingerprint to its installed commit."""
    try:
        return {tuple(entry[:-1]): entry[-1] for entry in json.loads(fingerprint)}
    except (ValueError, TypeError):
        return {}


def _previous_source_messages(
    identity: list[str], fingerprint: str, messages: list[str]
) -> list[str]:
    """Return a remote source's messages from the previous check, or none once its installed version moved."""
    name = identity[0]
    versions = _fingerprint_versions(fingerprint)
    key = tuple(identity)
    if key not in versions or versions[key] != (cli._get_installed_commit(name) or ""):
        return []
    return [
        message
        for message in messages
        if message.startswith(f"[{display_name(name)}] ")
        and getattr(message, "source", identity) == identity
    ]


class UpdateCheckFailure(str):
    """An update-check-failed message, with the identity of the source whose check failed."""

    source: list[str]

    def __new__(cls, message: str, source: list[str] | None = None) -> Self:
        failure = super().__new__(cls, message)
        failure.source = source or []
        return failure


def _previous_failures_or(
    identity: list[str],
    previous: tuple[str, list[str]] | None,
    check: Callable[[], list[str]],
) -> list[str]:
    """Return a source's failed checks from the previous check of the same source, or run the check when it had none."""
    failures: list[str] = [
        message
        for message in (previous or ("", []))[1]
        if isinstance(message, UpdateCheckFailure) and message.source == identity
    ]
    return failures or check()


def _update_check_or_failure(
    identity: list[str], check: Callable[[], list[str]]
) -> list[str]:
    """Run an update check, reporting a failed git call as a message.

    Returns:
        The check's messages, or a single update-check-failed message.
    """
    try:
        return check()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        reason = str(exc)
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            reason += " " + " ".join(stderr_text(exc).strip().splitlines()[-2:])
        reason = _URL_CREDENTIALS.sub(r"\1", reason)
        return [
            UpdateCheckFailure(
                f"[{display_name(identity[0])}] update check failed: {reason}", identity
            )
        ]


def _waiting_conflict_messages(name: str, source: str) -> list[str]:
    """Return a message per saved conflict branch or kept stash, and when local main waits on an unresolved conflict in its resolve worktree."""
    from llm_prompts.git.main_sync import resolve_worktree
    from llm_prompts.hooks.remedies import (
        RESOLVE_WORKTREE_INSTRUCTION,
        saved_conflict_notes,
    )
    from llm_prompts.tools.setup import GIT_TIMEOUT, _expand

    repo = _expand(source)
    if not (repo / ".git").is_dir():
        return []
    messages = saved_conflict_notes(repo, name)
    if not (work := resolve_worktree(repo)).exists():
        return messages
    try:
        probe = subprocess.run(
            ["git", "-C", str(work), "diff", "--name-only", "-z", "--diff-filter=U"],
            capture_output=True,
            check=False,
            timeout=GIT_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return messages
    listing = probe.stdout if probe.returncode == 0 else b""
    if unmerged := [
        path.decode(errors="surrogateescape") for path in listing.split(b"\0") if path
    ]:
        files = ", ".join(unmerged)
        messages.append(
            f"[{display_name(name)}] local main is waiting on a conflict in {work}: {files}."
        )
        messages.append(RESOLVE_WORKTREE_INSTRUCTION)
    return messages


def _fetch_args(repo: Path, ref: str) -> list[str]:
    """Return the update check's fetch arguments.

    They name the tracked branch and the release tags. Without a tracked branch, or with a pinned ``ref``, they name every remote head and tag.
    """
    from llm_prompts.git.main_sync import _lts_channel, run_git

    tracked = "" if ref else run_git(repo, "rev-parse", "--abbrev-ref", "@{u}").stdout
    remote, _, branch = tracked.strip().partition("/")
    if not branch:
        return ["--tags", "--force"]
    tags = ["+refs/tags/v*:refs/tags/v*"]
    if _lts_channel():
        tags.append("+refs/tags/lts:refs/tags/lts")
    return [remote, f"+refs/heads/{branch}:refs/remotes/{remote}/{branch}", *tags]


def _local_source_messages(
    name: str, source: str, ref: str = "", fetch: bool = True
) -> list[str]:
    """Return update-availability messages for a local-path git source.

    Args:
        name: The tool name.
        source: The configured source.
        ref: A remote branch, tag or commit to follow instead of the latest release tag.
        fetch: Whether to fetch before comparing against the remote refs.

    Returns:
        Message lines describing available updates, or an empty list.
    """
    from llm_prompts.git.main_sync import UPSTREAM, point_upstream, run_git, unreleased
    from llm_prompts.tools.setup import _expand, release_version

    repo = _expand(source)
    if not (repo / ".git").is_dir():
        return []

    if fetch:
        run_with_retries(
            ["git", "-C", str(repo), "fetch", "--quiet", *_fetch_args(repo, ref)],
            check=True,
            attempts=CHECK_ATTEMPTS,
            capture_output=True,
            text=True,
            timeout=CHECK_TIMEOUT,
        )
        cli._FETCHED_REPOS.add(repo)
    if not point_upstream(repo, ref):
        return []
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-list", "--count", f"HEAD..{UPSTREAM}"],
        capture_output=True,
        text=True,
        check=False,
        timeout=GIT_TIMEOUT,
    )
    if result.returncode != 0:
        return []

    count = int(result.stdout.strip())
    if count == 0:
        if not unreleased(repo):
            return []
        new = run_git(repo, "symbolic-ref", "--short", UPSTREAM).stdout.strip()
        return [
            f"[{display_name(name)}] update available: move main back to release {new}"
        ]

    subjects = _commit_subjects_between(repo, "HEAD", UPSTREAM, SHIPPED_PATHS)
    if subjects == []:
        return []
    new = run_git(repo, "symbolic-ref", "--short", UPSTREAM).stdout.strip()
    old = run_git(
        repo, "describe", "--tags", "--abbrev=0", "--match", "v*", "HEAD"
    ).stdout.strip()
    if not (release_version(new) and release_version(old)):
        heads = run_git(repo, "rev-parse", "--short=8", "HEAD", UPSTREAM).stdout.split()
        local, remote = (heads + ["", ""])[:2]
        return _format_update_message(name, subjects, local, remote)
    changelog = run_git(repo, "show", f"{UPSTREAM}:CHANGELOG.md").stdout
    return _format_update_message(
        name,
        subjects,
        release=(old, new),
        changelog=_changelog_url(github_api.base_remote_url(repo), new),
        sections=release_notes(changelog, old, new),
    )
