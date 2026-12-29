"""Runs the shell push gate on a branch that `contribute` pushes itself."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .leak_names import leak_block

if TYPE_CHECKING:
    from pathlib import Path


def branch_refspec(branch: str, name: str) -> str:
    """Return the refspec that pushes local ``branch`` to the remote branch ``name``."""
    return f"refs/heads/{branch}:refs/heads/{name}"


def push_block(repo: Path, remote: str, refspec: str) -> str | None:
    """Return the leak-name block a push of ``refspec`` gets, else None."""
    return leak_block(repo, ["push", remote, refspec], remote)
