"""Read a git remote's host, owner and name."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_REMOTE_REPO = re.compile(
    r"^(?:git\+)?(?:[a-z+]+://)?(?:[^/@]+@)?([^/:@]+)[/:]([^/:]+)/([^/:@#?]+?)(?:\.git)?/?(?:[@#?].*)?$"
)


def _remote_url(repo: Path, remote: str) -> str | None:
    completed = subprocess.run(
        ["git", "-C", str(repo), "remote", "get-url", remote],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else None


def parse_remote(url: str) -> tuple[str, str, str] | None:
    """Return the (host, owner, name) of a git remote or tool source URL, or None when it names no repo."""
    match = _REMOTE_REPO.match(url)
    return match.groups() if match else None  # type: ignore[return-value]


def base_remote_url(repo: Path) -> str:
    """Return the URL of ``repo``'s upstream remote, else origin, else ""."""
    return _remote_url(repo, "upstream") or _remote_url(repo, "origin") or ""
