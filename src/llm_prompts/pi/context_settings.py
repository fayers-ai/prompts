"""The ``config.toml`` settings of pi's extensions, and their checks."""

from __future__ import annotations

from typing import Any

from llm_prompts.config.values.lists import whole_numbers

PI_SETTINGS = (
    (
        "context",
        "ceiling_tokens",
        160_000,
        (
            "Context tokens at which a pi main session is told once to rewind"
            " or compact. Still past them a turn later, it compacts itself."
        ),
    ),
    (
        "context",
        "nudge_tokens",
        25_000,
        (
            "Tokens of context growth since the last checkpoint call at which"
            " a pi session gets a checkpoint reminder."
        ),
    ),
    (
        "context",
        "pace_minutes",
        (15, 5),
        (
            "Minutes left before the context limit at which a pi main"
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
    (
        "tuning",
        "warm_fork_max_tokens",
        60_000,
        (
            "Context tokens over which a pi fork starts cold with a summary instead"
            " of copying the session. A resumed fork whose prompt cache expired"
            " starts cold past 40% of it."
        ),
    ),
    (
        "tuning",
        "resume_rewind_tokens",
        48_000,
        (
            "Context tokens at which a resumed pi fork is told to rewind its"
            " finished detours first."
        ),
    ),
    (
        "tuning",
        "trim_step_tokens",
        20_000,
        (
            "Context tokens a pi fork grows after a trim steer before it is told to"
            " rewind again."
        ),
    ),
    (
        "tuning",
        "max_load_per_core",
        1.5,
        ("Load per core over which pi forks wait, except urgent ones."),
    ),
    (
        "tuning",
        "afk_target_forks",
        10,
        (
            "Live forks the pi AFK note asks main to keep running, so free slots"
            " above it are not staffed."
        ),
    ),
    (
        "tuning",
        "cache_miss_tokens",
        20_000,
        (
            "Cache write and miss size in tokens at which a pi session gets a"
            " prompt cache miss notice."
        ),
    ),
    (
        "tuning",
        "shell_dirs",
        (),
        (
            "Directories outside the session directory where a `cd` in pi's bash"
            " tool stays in effect for later calls."
        ),
    ),
)
"""The table, key, default and description of each setting.

Installed prompts read them all.
"""

PI_COUNTS = (
    "context.ceiling_tokens",
    "context.nudge_tokens",
    "tuning.warm_fork_max_tokens",
    "tuning.resume_rewind_tokens",
    "tuning.trim_step_tokens",
    "tuning.afk_target_forks",
    "tuning.cache_miss_tokens",
)
FOLD_SHAPES = ("message", "result")


def pace_minutes(value: object) -> list[int] | None:
    """Return ``context.pace_minutes`` as its minutes.

    Returns:
        The minutes, or None unless ``value`` is a list of whole numbers of at
        least 1, or the older space-separated string of them.
    """
    return whole_numbers(value)


def context_errors(config: dict[str, Any]) -> list[str]:
    """Return the problems of the ``[context]`` text settings in a parsed config."""
    table = config.get("context")
    if not isinstance(table, dict):
        return []
    errors = []
    if "pace_minutes" in table and pace_minutes(table["pace_minutes"]) is None:
        errors.append(
            "context.pace_minutes must be a list of whole numbers of at least 1,"
            f" got {table['pace_minutes']!r}"
        )
    if "fold_shape" in table and table["fold_shape"] not in FOLD_SHAPES:
        errors.append(
            f"context.fold_shape must be one of {', '.join(FOLD_SHAPES)},"
            f" got {table['fold_shape']!r}"
        )
    return errors


def tuning_errors(config: dict[str, Any]) -> list[str]:
    """Return the problem of ``tuning.max_load_per_core`` in a parsed config, if any."""
    table = config.get("tuning")
    if not isinstance(table, dict) or "max_load_per_core" not in table:
        return []
    load = table["max_load_per_core"]
    if isinstance(load, bool) or not isinstance(load, (int, float)) or load <= 0:
        return [f"tuning.max_load_per_core must be a number above 0, got {load}"]
    return []
