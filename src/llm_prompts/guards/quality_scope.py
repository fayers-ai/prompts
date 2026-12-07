"""Decides per repo whether the code-quality checks run."""

from __future__ import annotations

import subprocess
import time

from ..home import state_dir
from ..tools.setup import read_config
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

SINCE_FILE = "quality-since"


def _git(cwd: Path, *args: str) -> str | None:
    """Return the output of a git command in ``cwd``, or None when it fails."""
    try:
        ran = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return ran.stdout.strip() if ran.returncode == 0 else None


def _since() -> int:
    """Return the time quality checks were first seen on, writing it on the first call."""
    marker = state_dir(SINCE_FILE)
    try:
        return int(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        marker.parent.mkdir(parents=True, exist_ok=True)
        now = int(time.time())
        marker.write_text(str(now), encoding="utf-8")
        return now


def quality_paths(repo: Path, names: list[str]) -> list[str]:
    """Return the ``names`` under ``repo`` that the code-quality checks run on.

    A ``[projects]`` key holding a file decides for it. Otherwise the repo's own setting does.
    """
    from ..config.projects import project_value

    if read_config().get("quality", {}).get("enabled", False):
        _since()
    decided = {name: project_value("quality.enabled", repo / name) for name in names}
    fallback = (
        _repo_on(repo) if any(value is None for value in decided.values()) else False
    )
    return [
        name
        for name, value in decided.items()
        if (fallback if value is None else bool(value))
    ]


def _repo_on(cwd: Path) -> bool:
    quality = read_config().get("quality", {})
    if not quality.get("enabled", False):
        return False
    from ..github.api import base_remote_url, parse_remote

    since = _since()
    parsed = parse_remote(base_remote_url(cwd))
    repos = {key.lower(): value for key, value in quality.get("repos", {}).items()}
    if parsed and f"{parsed[1]}/{parsed[2]}".lower() in repos:
        return bool(repos[f"{parsed[1]}/{parsed[2]}".lower()])
    if _git(cwd, "rev-parse", "--is-shallow-repository") != "false":
        return False
    roots = _git(cwd, "log", "--max-parents=0", "--format=%ct", "HEAD")
    return not roots or min(map(int, roots.split())) >= since
