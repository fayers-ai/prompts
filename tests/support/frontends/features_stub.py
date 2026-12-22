"""A stand-in for the fai features that ``build_features`` reads from the sources."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fai_core import ToolRole

    from llm_prompts.render.core.features import FaiFeatures, FaiTool

ToolItem = (
    str | tuple[str, "ToolRole | None"] | tuple[str, "ToolRole | None", tuple[str, ...]]
)
GUARDS = "guards"


def _tool(item: ToolItem) -> tuple[str, FaiTool]:
    """Return the name and entry of one tools item."""
    parts: tuple[Any, ...] = (item,) if isinstance(item, str) else item
    name = parts[0]
    role = parts[1] if len(parts) > 1 else None
    params = parts[2] if len(parts) > 2 else ()
    tool: FaiTool = {"source": f"stub/{name}", "params": list(params)}
    if role is not None:
        tool["role"] = role.value
    return name, tool


def features_stub(
    tools: Iterable[ToolItem] = (),
    commands: Iterable[str] = (),
    features: Iterable[str] = (),
    *,
    plugin_on: bool = True,
) -> FaiFeatures:
    """Build fai features from names, in place of a real ``build_features``.

    Args:
        tools: Each tool as a name, or a tuple of name, role and params.
            The role and params may be left off.
        commands: The command names.
        features: The feature names.
        plugin_on: False gives no tools or commands, and only the ``guards`` feature,
            and only where it is passed.

    Returns:
        The fai features, each item with a made-up source path.
    """
    if not plugin_on:
        return {
            "plugin_on": False,
            "tools": {},
            "commands": {},
            "features": {
                name: {"source": f"stub/{name}"} for name in features if name == GUARDS
            },
        }
    return {
        "plugin_on": True,
        "tools": dict(_tool(item) for item in tools),
        "commands": {name: {"source": f"stub/{name}"} for name in commands},
        "features": {name: {"source": f"stub/{name}"} for name in features},
    }
