"""The words the lead's guards use for the way the session frontend delegates."""

from __future__ import annotations

from fai_core import ToolRole

from llm_prompts import frontends
from llm_prompts.guards.gate import session_frontend
from llm_prompts.render.core.features import session_features

FORK_CONTEXT = "fork-context"


def is_delegate(kwargs: dict[str, object]) -> bool:
    """Return whether the hook call comes from a delegate."""
    return bool(kwargs.get("agent_id"))


def delegate_phrase() -> str | None:
    """Return the phrase naming where the lead sends work, or None where it has none.

    A fork where the session frontend's fork inherits the lead's context, else its
    native spawn tool.
    """
    name = session_frontend()
    if FORK_CONTEXT in session_features(name)["features"]:
        return "a fork"
    found = frontends.load().get(name)
    tool = found.native_tools.get(ToolRole.SPAWN_AGENT) if found else None
    return f"a subagent through the {tool} tool" if tool else None
