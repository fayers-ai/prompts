"""Frontend facts that templates read from the fai-core definitions."""

from __future__ import annotations

from functools import cache
import json
from typing import TYPE_CHECKING

from jinja2 import pass_context

from llm_prompts import frontends
from llm_prompts.render.core.features import (
    PACKAGE_TOOLS_FILE,
    _entry_files,
    build_features,
)
from llm_prompts.render.core.headers import parse_header

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend, ToolRole
    from jinja2.runtime import Context

    from llm_prompts.render.core.features import FaiFeatures

_GUARDS = "guards"


def current_frontend(context: Context) -> type[Frontend]:
    """Return the frontend being rendered for.

    Args:
        context: Render context, whose ``AGENT`` names the frontend.

    Returns:
        The frontend class.
    """
    return frontends.get(str(context["AGENT"]))


def prompt_roots() -> tuple[Path, ...]:
    """Return the prompt roots, overlays first."""
    from llm_prompts.guards.push.submission import prompt_roots

    return tuple(prompt_roots())


@cache
def _known_names(roots: tuple[Path, ...]) -> dict[str, frozenset[str]]:
    """Collect the tool, command and feature names any frontend's sources ship.

    Args:
        roots: Prompt roots, overlays first.

    Returns:
        The names by kind, whatever each frontend's plugin switch says.
    """
    tools: set[str] = set()
    commands: set[str] = set()
    features: set[str] = {_GUARDS, "startup-blocks"}
    for frontend in frontends.load().values():
        for text in _entry_files(roots, frontend).values():
            header = parse_header(text)
            tools.update(tool.name for tool in header.tools)
            commands.update(header.commands)
            features.update(header.features, (f"key:{key}" for key in header.keys))
        for root in roots:
            package_tools = frontends.source_dir(root, frontend) / PACKAGE_TOOLS_FILE
            if package_tools.is_file():
                for package in json.loads(
                    package_tools.read_text(encoding="utf-8")
                ).values():
                    tools.update(package)
    return {
        "tools": frozenset(tools),
        "commands": frozenset(commands),
        "features": frozenset(features),
    }


def _check_known(kind: str, name: str) -> None:
    """Raise when no frontend's sources ship ``name``.

    Args:
        kind: ``tools``, ``commands`` or ``features``.
        name: The name a template asks about.

    Raises:
        LookupError: When no frontend ships the name.
    """
    if name not in _known_names(prompt_roots())[kind]:
        msg = f"no frontend ships the fai {kind.removesuffix('s')} {name!r}"
        raise LookupError(msg)


@pass_context
def has_fai_tool(context: Context, name: str, param: str | None = None) -> bool:
    """Report whether the frontend being rendered for ships a fai tool.

    Args:
        context: Render context, whose ``FEATURES`` holds the frontend's fai features.
        name: The tool name.
        param: A param the tool must list, or None.

    Returns:
        True when the frontend ships the tool, and the tool lists ``param`` where given.

    Raises:
        LookupError: When no frontend ships a tool of that name.
    """
    _check_known("tools", name)
    tool = context["FEATURES"]["tools"].get(name)
    return tool is not None and (param is None or param in tool["params"])


@pass_context
def has_fai_command(context: Context, name: str) -> bool:
    """Report whether the frontend being rendered for ships a fai command.

    Args:
        context: Render context, whose ``FEATURES`` holds the frontend's fai features.
        name: The command name.

    Returns:
        True when the frontend ships the command.

    Raises:
        LookupError: When no frontend ships a command of that name.
    """
    _check_known("commands", name)
    return name in context["FEATURES"]["commands"]


@pass_context
def has_fai_feature(context: Context, name: str) -> bool:
    """Report whether the frontend being rendered for ships a fai feature.

    Args:
        context: Render context, whose ``FEATURES`` holds the frontend's fai features.
        name: The feature name.

    Returns:
        True when the frontend ships the feature.

    Raises:
        LookupError: When no frontend ships a feature of that name.
    """
    _check_known("features", name)
    return name in context["FEATURES"]["features"]


def _role_tool_name(
    frontend: type[Frontend], features: FaiFeatures, role: ToolRole
) -> str | None:
    """Find the tool that fills a role, native tools first.

    Args:
        frontend: The frontend whose native tools are read.
        features: The frontend's fai features.
        role: The job the tool does.

    Returns:
        The tool's name, or None when no tool fills the role.
    """
    return frontend.tool_name(role) or next(
        (
            name
            for name, tool in features["tools"].items()
            if tool.get("role") == role.value
        ),
        None,
    )


def frontend_has_tool_role(frontend: type[Frontend], role: ToolRole) -> bool:
    """Report whether a frontend has a tool for a role, with no render context.

    Args:
        frontend: The frontend to check.
        role: The job the tool does.

    Returns:
        True when the frontend's native tools or its shipped fai tools fill the role.
    """
    return (
        _role_tool_name(frontend, build_features(frontend, prompt_roots()), role)
        is not None
    )


@pass_context
def has_tool_role(context: Context, role: ToolRole) -> bool:
    """Report whether the frontend being rendered for has a tool for a role.

    Args:
        context: Render context, whose ``AGENT`` names the frontend and whose
            ``FEATURES`` holds its fai features.
        role: The job the tool does.

    Returns:
        True when the frontend's native tools or its fai tools fill the role.
    """
    return (
        _role_tool_name(current_frontend(context), context["FEATURES"], role)
        is not None
    )


@pass_context
def tool_name(context: Context, role: ToolRole) -> str:
    """Return the frontend's name for a tool role.

    Args:
        context: Render context, whose ``AGENT`` names the frontend and whose
            ``FEATURES`` holds its fai features.
        role: The job the tool does.

    Returns:
        The native tool name, else the name of the fai tool that declares the role.

    Raises:
        LookupError: When the frontend has no tool for ``role``.
    """
    frontend = current_frontend(context)
    if (name := _role_tool_name(frontend, context["FEATURES"], role)) is None:
        msg = f"{frontend.name} has no {role.name} ({role.value}) tool"
        raise LookupError(msg)
    return name
