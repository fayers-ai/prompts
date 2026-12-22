from __future__ import annotations

from dataclasses import dataclass, field

from cline_hooks.core.state import PluginStateStore, counter


@dataclass
class _TurnsState:
    """Per-session turn count, edit and ask flags, and the subagents live at the last Stop."""

    count: int = counter()
    edited: bool = False
    asked: bool = False
    live_at_stop: list[str] = field(default_factory=list)


_store: PluginStateStore[_TurnsState] = PluginStateStore(
    "turns-state.json", _TurnsState
)

_AGENT_NUDGE_THRESHOLD = 50


def increment(task_id: str) -> int:
    """Increment and return the turn count for a session.

    Args:
        task_id: The session or task identifier.

    Returns:
        The new turn count after incrementing.
    """

    def bump(state: _TurnsState) -> int:
        state.count += 1
        return state.count

    return _store.update(task_id, bump)


def should_nudge_agents(turn_count: int, agent_count: int) -> bool:
    """Check whether to nudge for more subagent fan-out, based on usage rate.

    Checked every AGENT_NUDGE_THRESHOLD turns, targeting roughly one subagent
    per checkpoint, so it re-fires in a session that fanned out early and then
    ran on sequentially.

    Args:
        turn_count: The current turn count.
        agent_count: The number of subagent invocations recorded this session.

    Returns:
        True if an agent fan-out nudge should be shown.
    """
    if turn_count < _AGENT_NUDGE_THRESHOLD or turn_count % _AGENT_NUDGE_THRESHOLD != 0:
        return False
    return agent_count < turn_count // _AGENT_NUDGE_THRESHOLD


def mark_edited(task_id: str) -> None:
    """Record that a session has made a file edit.

    Args:
        task_id: The session or task identifier.
    """

    def mark(state: _TurnsState) -> None:
        state.edited = True

    _store.update(task_id, mark)


def has_edited(task_id: str) -> bool:
    """Check whether a session has made a file edit.

    Args:
        task_id: The session or task identifier.

    Returns:
        True if the session has edited a file.
    """
    return _store.get(task_id).edited


def _set_asked(task_id: str, *, asked: bool) -> None:
    """Record whether the session called the ask tool since the last user prompt.

    Args:
        task_id: The session or task identifier.
        asked: True once the ask tool runs, False at each user prompt.
    """

    def mark(state: _TurnsState) -> None:
        state.asked = asked

    _store.update(task_id, mark)


def reset(task_id: str) -> None:
    """Clear the turn count and edit record for a session.

    Args:
        task_id: The session or task identifier.
    """
    _store.reset(task_id)
