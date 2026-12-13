"""The `task_finished` telemetry event for a finished fork's ETA actuals row."""

from __future__ import annotations

from typing import Any

from llm_prompts import telemetry_core
from llm_prompts.common.telemetry import (
    _BUILT_IN_SUBAGENTS,
    _FORK_MODES,
    _SESSION_ROLES,
    _send_workflow,
)

_OUTCOMES = ("done", "found-it", "blocked", "failed", "lost", "cancelled")
_TASK_TYPES = (
    *("fix", "feature", "refactor", "docs", "test"),
    *("review", "research", "design", "chore", "unknown"),
)
_TYPE_SOURCES = ("work", "branch", "role")
_ESTIMATE_ERRORS = ((0.5, "<0.5"), (0.8, "0.5-0.8"), (1.25, "0.8-1.25"), (2, "1.25-2"))


def _estimate_error(minutes: float, estimate: float | None) -> str:
    """Return the range that a task's minutes fall in, as a share of its estimate."""
    if not estimate:
        return "none"
    share = minutes / estimate
    return next((name for limit, name in _ESTIMATE_ERRORS if share < limit), ">2")


def task_finished_properties(
    row: dict[str, Any], fork_mode: str | None
) -> dict[str, Any]:
    """Return the allowlisted codes and bucketed numbers of an actuals row."""
    key = row["key"]
    minutes = float(row["wallMs"]) / 60_000
    return {
        "type": key["type"] if key["type"] in _TASK_TYPES else "unknown",
        "type_source": key["typeSource"]
        if key["typeSource"] in _TYPE_SOURCES
        else "none",
        "role": key["role"] if key["role"] in _SESSION_ROLES else "other",
        "agent": _agent_name(key["agent"]),
        "fork_mode": fork_mode if fork_mode in _FORK_MODES else "other",
        "outcome": row["outcome"] if row["outcome"] in _OUTCOMES else "other",
        "turns": telemetry_core.bucket(int(row["turns"])),
        "tokens": telemetry_core.bucket(sum(int(n) for n in row["tokens"].values())),
        "minutes": telemetry_core.bucket(round(minutes)),
        "estimate_error": _estimate_error(minutes, row["estimate"]),
    }


def _agent_name(agent: str | None) -> str:
    """Return a built-in subagent's name, ``none`` for no agent, else ``other``."""
    if agent is None:
        return "none"
    return agent if agent in _BUILT_IN_SUBAGENTS else "other"


def send_task_finished(row: dict[str, Any], fork_mode: str | None) -> None:
    """Send a `task_finished` event for a finished fork's actuals row.

    Args:
        row: The actuals row. Only its allowlisted codes and bucketed numbers are sent.
        fork_mode: The fork's mode, one of `_FORK_MODES`, else "other".
    """
    _send_workflow("task_finished", task_finished_properties(row, fork_mode))
