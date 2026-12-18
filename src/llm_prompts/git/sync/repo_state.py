"""Checks of the state of a repo that block a sync, each in one ``git rev-parse``."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import shlex
import shutil
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

RunGit = Callable[..., subprocess.CompletedProcess[str]]
Markers = Sequence[tuple[str, str]]


def _git_paths(run: RunGit, repo: Path, *names: str) -> list[str]:
    return run(
        repo, "rev-parse", *(arg for name in names for arg in ("--git-path", name))
    ).stdout.splitlines()


def _operation_at(repo: Path, markers: Markers, paths: list[str]) -> str | None:
    return next(
        (
            operation
            for (_, operation), path in zip(markers, paths, strict=False)
            if (repo / path).exists()
        ),
        None,
    )


def git_running() -> bool:
    """Return whether a git process is running, ``True`` where that cannot be told."""
    if (exe := shutil.which("pgrep")) is None:
        return True
    try:
        pgrep = subprocess.run([exe, "-x", "git"], capture_output=True, check=False)
    except OSError:
        return True
    return pgrep.returncode == 0


def _lock_detail(repo: Path, index: str) -> str | None:
    lock = repo / f"{index}.lock"
    if not lock.is_file():
        return None
    if git_running():
        return f"{lock} exists and a git process is running, so it may be in use"
    return (
        f"{lock} is stale: it exists and no git process is running."
        f" Remove it with: rm {shlex.quote(str(lock))}"
    )


def operation_in_progress(run: RunGit, repo: Path, markers: Markers) -> str | None:
    """Return the operation in progress in ``repo``, or ``None``."""
    return _operation_at(
        repo, markers, _git_paths(run, repo, *(marker for marker, _ in markers))
    )


def index_lock(run: RunGit, repo: Path) -> str | None:
    """Return a detail naming the index lock of ``repo``, or ``None``."""
    return _lock_detail(repo, next(iter(_git_paths(run, repo, "index")), ""))


def blocked(run: RunGit, repo: Path, markers: Markers) -> str | None:
    """Return what blocks ``repo`` (an operation or an index lock), or ``None``."""
    paths = _git_paths(run, repo, *(marker for marker, _ in markers), "index")
    if (operation := _operation_at(repo, markers, paths[:-1])) is not None:
        return f"a {operation} is in progress"
    return _lock_detail(repo, paths[-1] if paths else "")
