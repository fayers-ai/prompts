"""Serialise the git fetches of one repository and recover from a ref race."""

from __future__ import annotations

from contextlib import contextmanager, suppress
import fcntl
from pathlib import Path
import re
import subprocess
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator

LOCK_NAME = "fai-fetch.lock"
REF_CONFLICT = re.compile(r"cannot lock ref|would clobber existing tag", re.IGNORECASE)
_POLL_SECONDS = 0.05
_PRUNE_TIMEOUT = 30


def common_dir(repo: Path) -> Path | None:
    """Return the git directory ``repo`` shares with its worktrees, if any."""
    dot_git = repo / ".git"
    if dot_git.is_dir():
        return dot_git
    with suppress(OSError, ValueError):
        text = dot_git.read_text(encoding="utf-8")
        gitdir = Path(text.split("gitdir:", 1)[1].strip())
        gitdir = gitdir if gitdir.is_absolute() else repo / gitdir
        common = gitdir / "commondir"
        if common.is_file():
            return (gitdir / common.read_text(encoding="utf-8").strip()).resolve()
        return gitdir
    return None


@contextmanager
def fetch_lock(repo: Path, timeout: float | None) -> Generator[None]:
    """Hold the fetch lock of ``repo``.

    Waits up to ``timeout`` seconds for another fetch to end, then goes on without it.
    """
    directory = common_dir(repo)
    handle = None
    if directory is not None:
        with suppress(OSError):
            handle = (directory / LOCK_NAME).open("a")
    locked = False
    if handle is not None:
        deadline = time.monotonic() + (timeout or 0)
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(_POLL_SECONDS)
    try:
        yield
    finally:
        if handle is not None:
            if locked:
                fcntl.flock(handle, fcntl.LOCK_UN)
            handle.close()


def prune_origin(repo: Path) -> None:
    """Drop the stale remote-tracking refs of ``origin`` a ref race leaves."""
    with suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run(
            ["git", "-C", str(repo), "remote", "prune", "origin"],  # ruff: ignore[start-process-with-partial-path]
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=_PRUNE_TIMEOUT,
        )
