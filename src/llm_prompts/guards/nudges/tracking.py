from __future__ import annotations

from typing import TYPE_CHECKING, Any

from cline_hooks.core.hook.hook_kwargs import TrackToolUseKwargs
from cline_hooks.core.parameters import (
    McpToolUse,
    ReadParameters,
    ShellParameters,
    SkillParameters,
    SpawnAgentParameters,
)
from cline_hooks.core.plugin import HooksPlugin
from cline_hooks.core.vocabulary import SHELL_TOOLS, CanonicalTool, PluginScope
from cline_hooks.state.track.agents import is_agent_tool, record_agent_use
from cline_hooks.state.track.memory import (
    is_memory_write,
    record_mcp_call,
    record_memory_write,
)
from cline_hooks.state.track.skills import record_skill, skill_key, skills_in_command
from fai_core import ToolRole

from llm_prompts import frontends
from llm_prompts.guards.gate import session_frontend
from llm_prompts.render.core.features import session_features

if TYPE_CHECKING:
    import logging

    from cline_hooks.core.plugin import HookResult

_FORK_TOOLS = frozenset({"fork", "fork_resume"})
_FORK_ROLES = frozenset({"reader", "writer", "team"})


def _record_skill_use(task_id: str, tool_name: str, parameters: dict[str, Any]) -> None:
    """Record any skill loaded by a tool call.

    Skills load via the canonical skill tool, a read of a SKILL.md or skill part file,
    or a shell command that reads one.

    Args:
        task_id: The session or task identifier.
        tool_name: The tool name as reported by the frontend.
        parameters: The tool parameters.
    """
    if tool_name == CanonicalTool.SKILL:
        skill_name = str(SkillParameters.build(parameters).skill)
        if skill_name:
            record_skill(task_id, skill_name)
    elif tool_name == CanonicalTool.READ:
        path = ReadParameters.build(parameters).path
        if path and (key := skill_key(path)):
            record_skill(task_id, key)
    elif tool_name in SHELL_TOOLS:
        for skill_name in skills_in_command(
            str(ShellParameters.build(parameters).command)
        ):
            record_skill(task_id, skill_name)


def _agent_code(raw_tool_name: str, spawn: SpawnAgentParameters) -> str:
    """Return the name an agent call is counted under, a fixed code for a pi fork call.

    A fork call counts as `<tool>:<role>`, its role `other` when not a known role, and a
    fork also adds `:cold` when it sets a model and `:from` when it starts from another fork.
    A fork without a role is a reader, and a resume without one keeps its role, counted `kept`.
    No value the call sets, such as the fork's name, is ever part of the code.

    Args:
        raw_tool_name: The tool name as the frontend sent it.
        spawn: The call's parameters.

    Returns:
        The code, or the subagent type (empty when none) for any other agent call.
    """
    if raw_tool_name not in _FORK_TOOLS:
        return spawn.subagent_type
    if not spawn.role:
        role = "reader" if raw_tool_name == "fork" else "kept"
    else:
        role = spawn.role if str(spawn.role) in _FORK_ROLES else "other"
    code = f"{raw_tool_name}:{role}"
    if raw_tool_name == "fork":
        code += ":cold" * bool(spawn.model) + ":from" * bool(spawn.from_)
    return code


def _fork_tool(raw_tool_name: str) -> str | None:
    """Return the fork tool the session frontend calls by ``raw_tool_name``.

    Args:
        raw_tool_name: The tool name as the frontend sent it.

    Returns:
        The fork tool's bare name, or None where the name is not a fork tool's wire name.
    """
    if not raw_tool_name.endswith(tuple(_FORK_TOOLS)):
        return None
    tools = session_features(session_frontend())["tools"]
    return next(
        (
            name
            for name in _FORK_TOOLS
            if name in tools and tools[name].get("wire") == raw_tool_name
        ),
        None,
    )


def _is_message_tool(raw_tool_name: str) -> bool:
    """Report whether a tool name is the session frontend's native send-message tool.

    Args:
        raw_tool_name: The tool name as the frontend sent it.

    Returns:
        True where the name is the native tool of the send-message role.
    """
    frontend = frontends.load().get(session_frontend())
    return frontend is not None and raw_tool_name == frontend.native_tools.get(
        ToolRole.SEND_MESSAGE
    )


class TrackingPlugin(HooksPlugin):
    """Records skill loads, memory writes, and agent-spawn tool use."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Record tool-use tracking state on the TrackToolUse scope.

        Args:
            hook_name: The hook event or plugin-scope name.
            logger: This plugin's hook-scoped child logger.
            **kwargs: Hook-specific keyword arguments.

        Returns:
            None; this plugin only records state, it never contributes notes.
        """
        if hook_name != PluginScope.TRACK_TOOL_USE:
            return None
        kw = TrackToolUseKwargs.build(kwargs)
        if kw.tool_name != CanonicalTool.MCP:
            _record_skill_use(kw.task_id, kw.tool_name, kw.parameters)
        if kw.mcp_tool_name is not None:
            record_mcp_call(
                kw.task_id,
                McpToolUse.build(kw.parameters).server_name,
                kw.mcp_tool_name,
            )
            if is_memory_write(kw.mcp_tool_name):
                record_memory_write(kw.task_id, kw.mcp_tool_name)
        fork = _fork_tool(kw.raw_tool_name)
        if fork or is_agent_tool(kw.tool_name):
            parameters = kw.parameters
            if kw.tool_name == CanonicalTool.MCP:
                parameters = McpToolUse.build(parameters).arguments
            spawn = SpawnAgentParameters.build(parameters)
            record_agent_use(
                kw.task_id,
                kw.tool_name,
                _agent_code(fork or kw.raw_tool_name, spawn),
            )
        elif _is_message_tool(kw.raw_tool_name):
            record_agent_use(kw.task_id, kw.tool_name)
        return None
