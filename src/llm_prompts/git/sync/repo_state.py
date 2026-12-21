"""Checks of the state of a repo that block a sync, each in one ``git rev-parse``."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
import shlex
import subprocess
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import os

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


def _link(path: Path) -> Path | None:
    try:
        return path.resolve()
    except OSError:
        return None


def _holds_lock(proc: Path, lock: Path) -> bool:
    try:
        fds = list((proc / "fd").iterdir())
    except OSError:
        return False
    return any(_link(fd) == lock for fd in fds)


def _git_in_repo(proc: Path, repo: Path) -> bool:
    try:
        name = (proc / "comm").read_text().strip()
    except OSError:
        return False
    cwd = _link(proc / "cwd")
    return name == "git" and cwd is not None and cwd.is_relative_to(repo)


def git_running(repo: Path, lock: Path, proc_root: Path = Path("/proc")) -> bool:
    """Return whether a process holds ``lock`` or a git runs in ``repo``.

    ``True`` where that cannot be told.
    """
    if not proc_root.is_dir():
        return True
    repo, lock = repo.resolve(), lock.resolve()
    procs = [p for p in proc_root.iterdir() if p.name.isdigit()]
    return any(_holds_lock(p, lock) or _git_in_repo(p, repo) for p in procs)


def _lock_detail(repo: Path, index: str) -> str | None:
    lock = repo / f"{index}.lock"
    if not lock.is_file():
        return None
    if git_running(repo, lock):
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


def blocked(run: RunGit, repo: Path, markers: Markers) -> str | None:
    """Return what blocks ``repo`` (an operation or an index lock), or ``None``."""
    paths = _git_paths(run, repo, *(marker for marker, _ in markers), "index")
    if (operation := _operation_at(repo, markers, paths[:-1])) is not None:
        return f"a {operation} is in progress"
    return _lock_detail(repo, paths[-1] if paths else "")


STALE_LOCK_AGE = 60.0


def _removed_empty(repo: Path, lock: Path, min_age: float) -> os.stat_result | None:
    """Unlink ``lock`` if it is old, empty, unheld and unchanged on a second look.

    Returns:
        The first stat of the removed lock, or ``None`` where it stays.
    """
    try:
        info = lock.stat()
    except OSError:
        return None
    if info.st_size or time.time() - info.st_mtime < min_age:
        return None
    if git_running(repo, lock):
        return None
    try:
        again = lock.stat()
        if (again.st_ino, again.st_mtime_ns, again.st_size) != (
            info.st_ino,
            info.st_mtime_ns,
            info.st_size,
        ):
            return None
        lock.unlink()
    except OSError:
        return None
    return info


def clear_stale_lock(
    repo: Path, index: str, min_age: float = STALE_LOCK_AGE
) -> str | None:
    """Remove an empty, old index lock of ``repo`` that no git holds.

    Old means older than ``min_age`` seconds.

    Returns:
        A line naming the removed lock with its mtime and size, or ``None``.
    """
    lock = repo / f"{index}.lock"
    info = _removed_empty(repo, lock, min_age) if index else None
    if info is None:
        return None
    mtime = datetime.fromtimestamp(info.st_mtime, tz=UTC).isoformat()
    return f"removed the stale empty {lock} (mtime {mtime}, size {info.st_size})"


def index_lock_cleared(run: RunGit, repo: Path) -> tuple[str | None, str | None]:
    """Clear a stale empty index lock of ``repo``, then name any lock left.

    Returns:
        A line naming a removed lock and a detail naming a lock left, or ``None``.
    """
    index = next(iter(_git_paths(run, repo, "index")), "")
    return clear_stale_lock(repo, index), _lock_detail(repo, index)
