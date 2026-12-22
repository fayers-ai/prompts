from __future__ import annotations

import random
from typing import TYPE_CHECKING

from cline_hooks.core.host.timing import local_now
from cline_hooks.core.parameters import ShellParameters
from cline_hooks.core.plugin import (
    HookResult,
    HooksPlugin,
    is_subagent,
    reset_on_lifecycle,
)
from cline_hooks.core.protocol import get_protocol
from cline_hooks.core.vocabulary import (
    FILE_EDIT_TOOLS,
    SHELL_TOOLS,
    CanonicalHook,
    CanonicalTool,
    PluginScope,
)
from cline_hooks.handlers.guards.ai_tells import ai_tell_message, find_ai_tells
from cline_hooks.state.track.agents import agent_use_count
from cline_hooks.state.track.finished import finished_keys, live_keys
from cline_hooks.state.track.memory import memory_available, memory_clause
from cline_hooks.state.track.retrospective import record_session
from cline_hooks.state.track.skills import is_wrap_up_skill

from llm_prompts.guards.delegation.delegation import is_read_only_command
from llm_prompts.guards.nudges.signals import (  # ruff: ignore[unused-import]
    _AGENT_NUDGE_REMINDER,
    _COMMIT_LINE_THRESHOLD,
    _COMMIT_REMINDER,
    _CORRECTION_PATTERNS,
    _CORRECTION_REMINDER,
    _DELEGATES_STOPPED_NUDGE,
    _DISMISSAL_NUDGE,
    _DISMISSAL_PATTERNS,
    _EARLY_MORNING_END,
    _INFO_PATTERNS,
    _INFO_REMINDER,
    _INFO_REMINDER_CHANCE,
    _LATE_EARLY_WARNING,
    _LATE_NIGHT_START,
    _RETRO_REMINDER,
    _RETRO_THRESHOLD,
    _SIDE_REQUEST_REMINDER,
    _SIDE_REQUEST_REMINDER_CHANCE,
    _TRAILING_MARKUP,
    _UNASKED_QUESTION_NUDGE,
    _contains_correction_signal,
    _contains_dismissal_signal,
    _contains_info_signal,
    _get_diff_line_count,
    _parse_diff_stat_line,
    agent_nudge_reminder,
)
from llm_prompts.guards.nudges.turns import (  # ruff: ignore[unused-import]
    _AGENT_NUDGE_THRESHOLD,
    _set_asked,
    _store,
    _TurnsState,
    has_edited,
    increment,
    mark_edited,
    reset,
    should_nudge_agents,
)

if TYPE_CHECKING:
    import logging


def _mark_shell_edit(task_id: str, tool_name: str, parameters: object) -> None:
    """Record an edit when a shell tool call runs a command that is not read-only.

    Args:
        task_id: The session or task identifier.
        tool_name: The tool name as reported by the frontend.
        parameters: The tool parameters.
    """
    if tool_name not in SHELL_TOOLS or not isinstance(parameters, dict):
        return
    command = ShellParameters.build(parameters).command
    if isinstance(command, str) and not is_read_only_command(command):
        mark_edited(task_id)


def _delegates_went_quiet(task_id: str) -> bool:
    """Record the subagents live at the lead's Stop, and spot any that vanished without finishing.

    Args:
        task_id: The lead session's identifier.

    Returns:
        True once, at the first lead Stop where a subagent live at the last Stop is neither live nor finished.
    """
    live = live_keys(task_id)
    finished = finished_keys(task_id)

    def mark(state: _TurnsState) -> bool:
        went_quiet = bool(set(state.live_at_stop) - live - finished)
        state.live_at_stop = sorted(live)
        return went_quiet

    return _store.update(task_id, mark)


class NudgesPlugin(HooksPlugin):
    """Assorted reminders: commit size, retrospective, dismissals, and prompt nudges."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Dispatch to the per-scope reminder builder.

        Args:
            hook_name: The hook event or plugin-scope name.
            logger: This plugin's hook-scoped child logger.
            **kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult carrying any reminders, or None.
        """
        if hook_name == CanonicalHook.POST_TOOL_USE:
            return self._post_tool_use(logger, kwargs)
        if hook_name == PluginScope.TOOL_FAILED:
            task_id = kwargs.get("task_id")
            tool_name = kwargs.get("tool_name")
            if (
                isinstance(task_id, str)
                and isinstance(tool_name, str)
                and not is_subagent(kwargs)
            ):
                _mark_shell_edit(task_id, tool_name, kwargs.get("parameters"))
            return None
        if hook_name == CanonicalHook.STOP:
            return self._stop(logger, kwargs)
        if hook_name == CanonicalHook.USER_PROMPT_SUBMIT:
            return self._user_prompt_submit(logger, kwargs)
        reset_on_lifecycle(hook_name, kwargs, reset)
        return None

    def _post_tool_use(
        self, logger: logging.Logger, kwargs: dict[str, object]
    ) -> HookResult | None:
        """Build the commit-size and retrospective reminders for a tool call.

        Args:
            logger: This plugin's hook-scoped child logger.
            kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult with any reminders, or None.
        """
        tool_name = kwargs.get("tool_name")
        task_id = kwargs.get("task_id")
        parameters = kwargs.get("parameters")
        workspace_roots = kwargs.get("workspace_roots")
        if not isinstance(tool_name, str) or not isinstance(task_id, str):
            return None
        notes: list[str] = []
        if not is_subagent(kwargs):
            if tool_name == CanonicalTool.ASK_USER:
                _set_asked(task_id, asked=True)
            if tool_name in FILE_EDIT_TOOLS:
                mark_edited(task_id)
                if isinstance(workspace_roots, list):
                    diff_lines = _get_diff_line_count(workspace_roots)
                    if diff_lines > _COMMIT_LINE_THRESHOLD:
                        notes.append(f"{_COMMIT_REMINDER} ({diff_lines} lines changed)")
            else:
                _mark_shell_edit(task_id, tool_name, parameters)
            if isinstance(parameters, dict) and is_wrap_up_skill(tool_name, parameters):
                count = record_session(task_id)
                if count is not None and count >= _RETRO_THRESHOLD:
                    notes.append(_RETRO_REMINDER.format(count=count))
        if notes:
            logger.debug("Fired post-tool-use reminder(s)")
        return HookResult(notes=notes) if notes else None

    def _stop(
        self, logger: logging.Logger, kwargs: dict[str, object]
    ) -> HookResult | None:
        """Build the dismissed-issue, unasked-question, AI-tell and delegates-stopped nudges for a turn's end.

        Args:
            logger: This plugin's hook-scoped child logger.
            kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult with the nudge, or None.
        """
        transcript_path = kwargs.get("transcript_path")
        protocol = get_protocol()
        task_id = str(kwargs.get("task_id", ""))
        notes: list[str] = []
        if isinstance(transcript_path, str) and _contains_dismissal_signal(
            protocol.transcript.turn_assistant_text(transcript_path)
        ):
            logger.debug("Fired dismissed-issue nudge")
            memory = memory_clause(task_id, "memory task/ entity or ")
            notes.append(_DISMISSAL_NUDGE.format(memory=memory))
        last_message = str(kwargs.get("last_assistant_message", ""))
        if tells := find_ai_tells(last_message):
            logger.debug("Fired AI-tell nudge")
            notes.append(
                f"{ai_tell_message(tells)} SHOULD avoid them in later messages."
            )
        ask_tools = [
            name
            for name, tool in protocol.tool_map.items()
            if tool == CanonicalTool.ASK_USER
        ]
        if (
            ask_tools
            and last_message.rstrip(_TRAILING_MARKUP).endswith("?")
            and not is_subagent(kwargs)
            and not _store.get(task_id).asked
        ):
            logger.debug("Fired unasked-question nudge")
            notes.append(_UNASKED_QUESTION_NUDGE.format(tools=" or ".join(ask_tools)))
        if not is_subagent(kwargs) and _delegates_went_quiet(task_id):
            logger.debug("Fired delegates-stopped nudge")
            notes.append(_DELEGATES_STOPPED_NUDGE)
        return HookResult(notes=notes) if notes else None

    def _user_prompt_submit(
        self, logger: logging.Logger, kwargs: dict[str, object]
    ) -> HookResult | None:
        """Build the session-length, fan-out, timing, and signal reminders.

        Args:
            logger: This plugin's hook-scoped child logger.
            kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult with any reminders, or None.
        """
        task_id = kwargs.get("task_id")
        message = kwargs.get("message")
        if not isinstance(task_id, str) or not isinstance(message, str):
            return None
        notes: list[str] = []
        _set_asked(task_id, asked=False)
        turn_count = increment(task_id)
        if should_nudge_agents(turn_count, agent_use_count(task_id)) and (
            reminder := agent_nudge_reminder(turn_count)
        ):
            notes.append(reminder)
        hour = local_now().hour
        if hour >= _LATE_NIGHT_START or hour < _EARLY_MORNING_END:
            notes.append(_LATE_EARLY_WARNING)
        if _contains_correction_signal(message):
            if not is_subagent(kwargs):
                memory = memory_clause(
                    task_id,
                    "MUST persist the correction to memory silently, without mentioning it in the reply. ",
                )
                notes.append(_CORRECTION_REMINDER.format(memory=memory))
        elif (
            (_contains_info_signal(message) or random.random() < _INFO_REMINDER_CHANCE)
            and _store.get(task_id).edited
            and memory_available(task_id)
        ):
            notes.append(_INFO_REMINDER)
        if random.random() < _SIDE_REQUEST_REMINDER_CHANCE:
            notes.append(_SIDE_REQUEST_REMINDER)
        if notes:
            logger.debug("Fired user-prompt-submit reminder(s)")
        return HookResult(notes=notes) if notes else None
