"""Detect a PR that changes architecture decision records."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .commands import _run_with_retries

if TYPE_CHECKING:
    from pathlib import Path

ADR_DIR = "docs/adr/"


def touches_adr(repo: Path, owner: str, name: str, number: int) -> bool:
    """Return whether PR ``number`` changes a file under ``docs/adr/``."""
    paths = _run_with_retries(
        ["gh", "api", f"repos/{owner}/{name}/pulls/{number}/files", "--paginate"]
        + ["--jq", ".[].filename"],
        repo,
    ).splitlines()
    return any(path.startswith(ADR_DIR) for path in paths)
