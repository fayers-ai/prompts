"""Checks of the state of a repo that block a sync, each in one ``git rev-parse``."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
import shlex
import subprocess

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


def index_lock(run: RunGit, repo: Path) -> str | None:
    """Return a detail naming the index lock of ``repo``, or ``None``."""
    return _lock_detail(repo, next(iter(_git_paths(run, repo, "index")), ""))


def blocked(run: RunGit, repo: Path, markers: Markers) -> str | None:
    """Return what blocks ``repo`` (an operation or an index lock), or ``None``."""
    paths = _git_paths(run, repo, *(marker for marker, _ in markers), "index")
    if (operation := _operation_at(repo, markers, paths[:-1])) is not None:
        return f"a {operation} is in progress"
    return _lock_detail(repo, paths[-1] if paths else "")
