"""Reset local main to its base when every commit on main is already upstream."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import main_sync

if TYPE_CHECKING:
    from pathlib import Path

PRE_RESET_PREFIX = "llm-prompts/pre-reset-main-"


def _lines(repo: Path, *args: str) -> list[str]:
    return main_sync.run_git(repo, *args).stdout.split()


def reset_message(repo: Path, base: str) -> str | None:
    """Reset main to ``base`` if each commit ahead of it has its changes there.

    The old main is kept as a ``PRE_RESET_PREFIX`` branch.

    Returns:
        A message saying main was reset, else None.
    """
    shas = _lines(repo, "rev-list", f"{base}..main")
    if not shas or _lines(repo, "rev-list", "--merges", f"{base}..main"):
        return None
    if not all(main_sync.holds_changes(repo, base, sha) for sha in shas):
        return None
    old = shas[0]
    backup = f"{PRE_RESET_PREFIX}{old[:12]}"
    if main_sync.run_git(repo, "branch", "--force", backup, old).returncode != 0:
        return None
    head = main_sync.run_git(repo, "symbolic-ref", "--short", "-q", "HEAD")
    moved = (
        main_sync.run_git(repo, "reset", "--keep", base)
        if head.stdout.strip() == "main"
        else main_sync.run_git(repo, "update-ref", "refs/heads/main", base, old)
    )
    if moved.returncode != 0:
        main_sync.run_git(repo, "branch", "--delete", "--force", backup)
        return None
    return f"main reset to {base}: its commits are upstream (old main kept as {backup})"
