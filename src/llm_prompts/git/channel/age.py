"""The update channel: how old a release must be to be followed."""

from __future__ import annotations

import time

LTS_MIN_AGE_DAYS = 7
"""How old a release must be for the ``lts`` update channel to follow it."""


def min_age_days() -> int:
    """Return the days a release must age, or 0 for the latest.

    Returns:
        The minimum age of a release in days.
    """
    from llm_prompts.common.exit_reason import ExitReason
    from llm_prompts.config.settings import configured

    try:
        return LTS_MIN_AGE_DAYS if configured("update.channel") == "lts" else 0
    except ExitReason:
        return 0


def tags_aged(listing: list[str], days: int) -> list[str]:
    """Pick the tags of ``name unix-time`` lines that are at least ``days`` old.

    Returns:
        The tag names.
    """
    cutoff = time.time() - days * 86400
    pairs = (line.partition(" ") for line in listing)
    return [tag for tag, _, made in pairs if made.isdigit() and int(made) <= cutoff]
