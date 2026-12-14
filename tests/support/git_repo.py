"""Build throwaway git repos for tests."""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_GIT = shutil.which("git") or "git"


def git(repo: Path, *args: str) -> str:
    """Run git in ``repo`` as a fixed test identity.

    Returns:
        Its stdout, stripped.
    """
    return subprocess.run(
        [_GIT, "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def tagged_remote(tmp_path: Path) -> Path:
    """Create ``remote`` under ``tmp_path``, with one commit tagged ``v0.1.0``.

    Returns:
        The remote's path.
    """
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "main")
    git(remote, "commit", "-q", "--allow-empty", "-m", "base")
    git(remote, "tag", "v0.1.0")
    return remote


def staged_repo(tmp_path: Path) -> Path:
    """Create ``repo`` under ``tmp_path``, with one commit and a staged change.

    Returns:
        The repo's path.
    """
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "remote", "add", "origin", ".")
    (path / "a.txt").write_text("a\n")
    git(path, "add", "a.txt")
    git(path, "commit", "-q", "-m", "base")
    (path / "a.txt").write_text("b\n")
    git(path, "add", "a.txt")
    return path


def linked_worktree(repo: Path, tmp_path: Path) -> Path:
    """Add ``worktree`` under ``tmp_path``, linked to ``repo`` on branch ``work``.

    Returns:
        The worktree's path.
    """
    path = tmp_path / "worktree"
    git(repo, "worktree", "add", "-q", "-b", "work", str(path))
    return path
