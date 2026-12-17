"""Record the commit a remote check resolved for a plugin checkout."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from ...git.main_sync import UPSTREAM
from ..setup import GIT_TIMEOUT

if TYPE_CHECKING:
    from pathlib import Path


def _record_resolved_target(checkout: Path, sha: str | None) -> None:
    """Record the commit the remote check resolved for a plugin checkout, or clear it when the ref resolved to nothing.

    Raises:
        subprocess.CalledProcessError: If the record cannot be written or cleared.
    """
    update = ["-d", UPSTREAM] if sha is None else [UPSTREAM, sha]
    subprocess.run(
        ["git", "-C", str(checkout), "update-ref", *update],
        capture_output=True,
        check=True,
        timeout=GIT_TIMEOUT,
    )


def _resolved_target(checkout: Path) -> str | None:
    """Return the commit the last remote check resolved for a plugin checkout, or ``None`` if it recorded none."""
    result = subprocess.run(
        [
            "git",
            "-C",
            str(checkout),
            "rev-parse",
            "--verify",
            "--quiet",
            f"{UPSTREAM}^{{commit}}",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=GIT_TIMEOUT,
    )
    return result.stdout.strip() if result.returncode == 0 else None
