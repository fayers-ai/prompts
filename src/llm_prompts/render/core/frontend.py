"""Frontend facts that templates read from the fai-core definitions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from jinja2 import pass_context

from llm_prompts import frontends

if TYPE_CHECKING:
    from fai_core import Frontend, ToolRole
    from jinja2.runtime import Context


def current_frontend(context: Context) -> type[Frontend]:
    """Return the frontend being rendered for.

    Args:
        context: Render context, whose ``AGENT`` names the frontend.

    Returns:
        The frontend class.
    """
    return frontends.get(str(context["AGENT"]))


@pass_context
def tool_name(context: Context, role: ToolRole) -> str:
    """Return the frontend's native name for a tool role.

    Args:
        context: Render context, whose ``AGENT`` names the frontend.
        role: The job the tool does.

    Returns:
        The frontend's own name for the tool.

    Raises:
        LookupError: When the frontend has no tool for ``role``.
    """
    frontend = current_frontend(context)
    if (name := frontend.tool_name(role)) is None:
        msg = f"{frontend.name} has no {role.name} tool"
        raise LookupError(msg)
    return name
