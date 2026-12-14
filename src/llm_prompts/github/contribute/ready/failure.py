"""Describe a command or file failure that stopped the ready PR body check."""

from __future__ import annotations

import shlex
import subprocess

from ..commands import first_stderr_line


def ready_check_failure(error: subprocess.CalledProcessError | OSError) -> str:
    """Return what failed, so a git, gh or node failure is not reported as a missing PR template."""
    if isinstance(error, subprocess.CalledProcessError):
        cmd = (
            error.cmd if isinstance(error.cmd, str) else shlex.join(map(str, error.cmd))
        )
        return f"{cmd} failed: {first_stderr_line(error)}"
    return f"PR body check could not run: {error}"
