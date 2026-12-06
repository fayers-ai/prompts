"""Waits for a PR's pending CI before `contribute ready` reads it."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from llm_prompts.watch.core.runner import watch

if TYPE_CHECKING:
    from llm_prompts.watch.core.source import Fields
    from llm_prompts.watch.sources.github_pr import GithubPrSource

CI_TIMEOUT_S = 1800
READY_UNTILS = ["ci", "merge_blocked"]


def poll_ready(source: GithubPrSource, wait: bool) -> Fields:
    """Return the PR fields, watching a pending CI first when `wait`."""
    if wait and source.poll()["ci"] == "pending":
        watch([source], READY_UNTILS, interval=None, timeout=CI_TIMEOUT_S)
    return source.poll()


def note_pending(ci: str, slug: str, number: int) -> None:
    """Print to stderr the command that waits for a pending CI."""
    if ci == "pending":
        print(
            f"Wait with: llm-prompts watch gh-pr --repo {slug} {number} --until ci,"
            " or pass --wait.",
            file=sys.stderr,
        )
