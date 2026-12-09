"""Find where a branch tip conflicts with the tips of other open PRs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.git.conflict.base import conflicted_paths
from llm_prompts.git.main_sync import run_git

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


def pending_conflicts(
    repo: Path, base: str, tip: str, others: Iterable[tuple[int, str, str]]
) -> str:
    """Return the open PRs whose tips conflict with ``tip``, and in which paths.

    ``others`` holds each other open PR's number, branch and tip. A tip that
    lacks ``base`` is skipped, as changes that landed on ``base`` since would
    show as false conflicts.

    Returns:
        One warning per conflicting PR, joined by "; ", or "" when none conflicts.
    """

    def fresh(sha: str) -> bool:
        return run_git(repo, "merge-base", "--is-ancestor", base, sha).returncode == 0

    if not fresh(tip):
        return ""
    found = []
    for number, branch, other in others:
        if other == tip or not fresh(other):
            continue
        if paths := conflicted_paths(repo, tip, other):
            found.append(
                f"conflicts with PR #{number} ({branch}) in {paths},"
                " the second to land must rebase"
            )
    return "; ".join(found)
