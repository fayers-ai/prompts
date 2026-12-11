"""The conventional commit form a PR title takes where recent commits use it."""

from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_CONVENTIONAL = re.compile(r"^[a-z]+(\([^()\s]+\))?!?: \S")


def title_problem(repo: Path, title: str) -> str:
    """Return why ``title`` breaks the ``type(scope): subject`` form.

    Return "" where it holds or most of ``repo``'s last 20 commits do not use it.
    """
    if _CONVENTIONAL.match(title):
        return ""
    try:
        log = subprocess.run(
            [
                "/usr/bin/git",
                *("-C", str(repo), "log", "--no-merges", "-n", "20", "--format=%s"),
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return ""
    subjects = log.splitlines()
    if sum(bool(_CONVENTIONAL.match(s)) for s in subjects) * 2 <= len(subjects):
        return ""
    return (
        f"PR title {title!r} is not a conventional commit."
        " Use the form `type(scope): subject`."
    )
