"""Keep a primary checkout current with its remote, never touching local work."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_TIMEOUT = 60


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],  # ruff: ignore[start-process-with-partial-path]
        capture_output=True,
        text=True,
        check=False,
        timeout=_TIMEOUT,
    )


def _fetch(repo: Path) -> None:
    _git(repo, "fetch", "--quiet", "--prune")


def _counts(repo: Path) -> tuple[str, int, int] | None:
    """Return the upstream ref and the commits the branch is ahead and behind it."""
    upstream = _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if upstream.returncode:
        return None
    ref = upstream.stdout.strip()
    counted = _git(repo, "rev-list", "--left-right", "--count", f"HEAD...{ref}")
    if counted.returncode:
        return None
    ahead, behind = (int(part) for part in counted.stdout.split())
    return ref, ahead, behind


def _plural(count: int) -> str:
    return f"{count} commit{'s' if count != 1 else ''}"


def behind_note(repo: Path) -> str | None:
    """Return a note when the checkout is behind its upstream, as last fetched."""
    found = _counts(repo)
    if found is None or not found[2]:
        return None
    ref, ahead, behind = found
    extra = f" and {_plural(ahead)} ahead" if ahead else ""
    return f"{repo} is {_plural(behind)} behind {ref}{extra}."


def refresh(repo: Path) -> str | None:
    """Fetch the remote and fast-forward a clean checkout that has no local commits.

    Returns:
        A note that says how far the checkout is behind when it cannot be
        fast-forwarded, else None.
    """
    _fetch(repo)
    note = behind_note(repo)
    if note is None:
        return None
    clean = not _git(
        repo, "status", "--porcelain", "--untracked-files=no"
    ).stdout.strip()
    found = _counts(repo)
    if (
        clean
        and found
        and not found[1]
        and _git(repo, "merge", "--ff-only", found[0]).returncode == 0
    ):
        return None
    return note


def remote_path(repo: Path) -> str | None:
    """Return the checkout's origin as ``host/path`` for any git host, else None."""
    url = _git(repo, "remote", "get-url", "origin").stdout.strip()
    if not url:
        return None
    url = url.removesuffix(".git").removesuffix("/")
    url = url.split("://", 1)[-1].rpartition("@")[2]
    return url.replace(":", "/", 1) if "://" not in url else url
