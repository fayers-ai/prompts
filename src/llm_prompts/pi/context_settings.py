"""The ``config.toml`` settings of pi's checkpoint extension, and their checks."""

from __future__ import annotations

from typing import Any

PI_SETTINGS = (
    (
        "context",
        "ceiling_tokens",
        160_000,
        (
            "Context tokens at which a pi main session is told once to rewind,"
            " then compact."
        ),
    ),
    (
        "context",
        "nudge_tokens",
        25_000,
        (
            "Tool-result tokens since the last checkpoint call at which a pi session"
            " gets a checkpoint reminder."
        ),
    ),
    (
        "context",
        "pace_minutes",
        "15 5",
        (
            "Space-separated minutes left before the context limit at which a pi main"
            " session gets a pace note. The limit is the lower of ceiling_tokens and"
            " the window minus pi's compaction reserve."
        ),
    ),
    (
        "context",
        "fold_shape",
        "message",
        (
            "Where a pi checkpoint rewind puts its fold: message adds a separate"
            " message, result puts it in the rewind's tool result."
        ),
    ),
)
"""The table, key, default and description of each setting.

Installed prompts read them all.
"""

PI_COUNTS = ("context.ceiling_tokens", "context.nudge_tokens")
FOLD_SHAPES = ("message", "result")


def pace_minutes(value: object) -> list[int] | None:
    """Return ``context.pace_minutes`` as its minutes.

    Returns:
        The minutes, or None unless ``value`` is space-separated whole numbers of
        at least 1.
    """
    parts = str(value).split()
    if not isinstance(value, str) or not all(part.isdigit() for part in parts):
        return None
    minutes = [int(part) for part in parts]
    return minutes if all(minutes) else None


def context_errors(config: dict[str, Any]) -> list[str]:
    """Return the problems of the ``[context]`` text settings in a parsed config."""
    table = config.get("context")
    if not isinstance(table, dict):
        return []
    errors = []
    if "pace_minutes" in table and pace_minutes(table["pace_minutes"]) is None:
        errors.append(
            "context.pace_minutes must be space-separated whole numbers of at least 1,"
            f" got {table['pace_minutes']!r}"
        )
    if "fold_shape" in table and table["fold_shape"] not in FOLD_SHAPES:
        errors.append(
            f"context.fold_shape must be one of {', '.join(FOLD_SHAPES)},"
            f" got {table['fold_shape']!r}"
        )
    return errors
