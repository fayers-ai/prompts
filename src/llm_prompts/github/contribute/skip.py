"""Reasons to skip a branch."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import subprocess
import tomllib

from ...git.worktrees import WorktreeEntry
from .commands import _branch_exists, _commit_identity, _commit_shas, _contains


def _branch_pins(pyproject: str) -> dict[str, str]:
    """Return each ``[tool.uv.sources]`` git source of ``pyproject`` that is pinned to a branch, mapped to its branch."""
    try:
        sources = tomllib.loads(pyproject).get("tool", {}).get("uv", {}).get("sources")
    except tomllib.TOMLDecodeError:
        return {}
    return {
        name: source["branch"]
        for name, source in (sources or {}).items()
        if isinstance(source, dict) and "git" in source and "branch" in source
    }


def _pyproject_at(repo: Path, ref: str) -> str:
    """Return the text of ``pyproject.toml`` at ``ref``, empty when there is none."""
    shown = subprocess.run(
        ["git", "-C", str(repo), "show", f"{ref}:pyproject.toml"],
        capture_output=True,
        text=True,
        check=False,
    )
    return shown.stdout if shown.returncode == 0 else ""


def _new_branch_pin(repo: Path, base: str, tip: str) -> str | None:
    """Return a note on a branch pin that commit ``tip`` adds or changes against ``base``, or None."""
    before = _branch_pins(_pyproject_at(repo, base))
    for name, branch in _branch_pins(_pyproject_at(repo, tip)).items():
        if before.get(name) != branch:
            return f"it pins {name} to the branch {branch} in [tool.uv.sources]"
    return None


def _on_main_only(repo: Path, base: str, entry: WorktreeEntry, sha: str) -> bool:
    """Return whether ``sha`` is on local main but not on ``base`` and is not the entry's own copy."""
    return (
        _contains(repo, sha, "main")
        and not _contains(repo, sha, base)
        and _commit_identity(repo, sha) != entry.copied
    )


def _held_branch(
    repo: Path,
    base: str,
    entry: WorktreeEntry,
    commits: Sequence[str],
    entries: Sequence[WorktreeEntry],
) -> str | None:
    """Return a branch whose first commit, in any version, is among ``commits``.

    A branch sharing its first commit with another holds it only when it has more commits.
    """
    identities = [_commit_identity(repo, sha) for sha in commits]
    for other in entries:
        if other.branch == entry.branch or not _branch_exists(repo, other.branch):
            continue
        theirs = _commit_shas(repo, base, f"refs/heads/{other.branch}")
        first = _commit_identity(repo, theirs[0]) if theirs else None
        if first in identities and (
            first != identities[0] or len(theirs) < len(commits)
        ):
            return other.branch
    return None


def _skip_reason(
    repo: Path,
    base: str,
    entry: WorktreeEntry,
    ref: str,
    entries: Sequence[WorktreeEntry],
) -> str | None:
    """Return why ``ref`` is not copied or pushed, or None when it has commits of its own on its floor."""
    commits = _commit_shas(repo, base, ref)
    if not commits:
        return "no commits"
    local_main = [sha for sha in commits if _on_main_only(repo, base, entry, sha)]
    if held := _held_branch(repo, base, entry, commits, entries):
        declared = any(
            link.branch == held and link.repo == entry.repo for link in entry.depends_on
        )
        if declared:
            return f"waiting for {held} to merge"
        return f"holds commits of {held}"
    return "holds local main commits" if local_main else None
