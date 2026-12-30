"""Cline-hooks plugin that tells the user their llm-prompts config file is broken."""

from __future__ import annotations

from cline_hooks.core.plugin import HookResult, UserFacingNote

from llm_prompts.config.file import config_problem
from llm_prompts.guards.gate import UpdateSafePlugin
from llm_prompts.hooks.remedies import user_channel


class BrokenConfigNotice(UpdateSafePlugin):
    """Reports a config file that the hooks replace with the default settings."""

    def on_hook(self, hook_name: str, **kwargs: object) -> HookResult | None:
        """Return a session note naming the config file and its problem, or None.

        Args:
            hook_name: The hook event name.
            **kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult for a main-session TaskStart with a broken config
            file, otherwise None.
        """
        if hook_name != "TaskStart" or kwargs.get("agent_type"):
            return None
        if (problem := config_problem()) is None:
            return None
        text = (
            "The llm-prompts config file is broken,"
            " so the guards run on their default settings.\n"
            f"{problem}\n"
            "Fix the file to get your own settings back."
        )
        # Only a frontend without a user channel gets the model note.
        notes = [] if user_channel() else [text]
        return HookResult(notes=notes, user_notes=[UserFacingNote(user_text=text)])
