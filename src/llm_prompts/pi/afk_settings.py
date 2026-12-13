"""The ``config.toml`` settings of pi's AFK limits, besides ``afk.limit_factor``."""

from __future__ import annotations

AFK_SETTINGS = (
    (
        "afk",
        "max_work",
        10,
        (
            "Most user asks in progress at once in a pi session while it is AFK."
            " It replaces work.max_in_flight in that session and"
            " limit_factor does not scale it. Whole number of at least 1."
        ),
    ),
    (
        "afk",
        "max_pending_asks",
        5,
        (
            "Most pinned asks that wait on the user at once in a pi session"
            " while it is AFK. It replaces asks.max_pending in that session."
            " Whole number of at least 1."
        ),
    ),
)
"""The table, key, default and description of each setting."""

AFK_COUNTS = ("afk.max_work", "afk.max_pending_asks")
