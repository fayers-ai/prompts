"""The CI wait of `contribute ready --wait`, and the note shown without it."""

from __future__ import annotations

import sys

CI_TIMEOUT_S = 1800
READY_UNTILS = ["ci", "ci=none", "merge_blocked"]


def note_pending(ci: str, slug: str, number: int) -> None:
    """Print to stderr the command that waits for a pending CI."""
    if ci == "pending":
        print(
            f"Wait with: llm-prompts watch gh-pr --repo {slug} {number} --until ci.",
            file=sys.stderr,
        )
