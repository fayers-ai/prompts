"""The agent-team clause that a handoff-style nudge adds where a team is active."""

from __future__ import annotations

from cline_hooks.state.track.agents import has_agent_use

from llm_prompts import frontends
from llm_prompts.guards.gate import session_frontend
from llm_prompts.render.core.features import runtime_features

_COMPACT_TOOL = "compact_now"
_TEAM_ACTIVE_CLAUSE = (
    "An agent team appears to be active this session. Before handing off, MUST "
    "collect each teammate's progress into memory/TODOs and stop the team so it "
    "does not keep running after this session ends."
)
_COMPACT_TEAM_ACTIVE_CLAUSE = (
    "An agent team appears to be active this session. Before compacting, MUST "
    "collect each teammate's progress into the summary."
)


def _compacts_in_place() -> bool:
    """Report whether the session frontend compacts in place of handing off.

    Returns:
        True where the session frontend's runtime features list the compact_now tool.
    """
    frontend = frontends.load().get(session_frontend())
    return frontend is not None and _COMPACT_TOOL in runtime_features(frontend)["tools"]


def with_team_clause(note: str, task_id: str) -> str:
    """Append the agent-team-stop clause to a nudge when a team is active.

    Args:
        note: The base nudge text.
        task_id: The session or task identifier.

    Returns:
        The note, with the team clause appended when an agent team is active.
    """
    if has_agent_use(task_id):
        clause = (
            _COMPACT_TEAM_ACTIVE_CLAUSE if _compacts_in_place() else _TEAM_ACTIVE_CLAUSE
        )
        return f"{note}\n\n{clause}"
    return note
