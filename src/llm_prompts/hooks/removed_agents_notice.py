"""Cline-hooks plugin that tells the user to uninstall agents llm-prompts no longer supports."""

from __future__ import annotations

from cline_hooks.core.plugin import HookResult, UserFacingNote

from ..guards.gate import UpdateSafePlugin
from ..render.manifest import read_manifest
from .remedies import user_channel


class RemovedAgentsNotice(UpdateSafePlugin):
    """Reports removed agents that llm-prompts still manages."""

    def on_hook(self, hook_name: str, **kwargs: object) -> HookResult | None:
        """Return a session note naming the uninstall commands, or None.

        Args:
            hook_name: The hook event name.
            **kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult for a main-session TaskStart with removed agents
            still in the manifest, otherwise None.
        """
        if hook_name != "TaskStart" or kwargs.get("agent_type"):
            return None
        from ..install import REMOVED_AGENTS

        manifest = read_manifest()
        commands = [
            f"fai-prompts uninstall {n}" for n in REMOVED_AGENTS if n in manifest
        ]
        if not commands:
            return None
        text = (
            "These agents are no longer supported, so llm-prompts no longer updates them.\n"
            "Run each command to remove one:\n" + "\n".join(commands)
        )
        # The user owns these commands. Only a frontend without a user channel gets the model note.
        notes = [] if user_channel() else [text]
        return HookResult(notes=notes, user_notes=[UserFacingNote(user_text=text)])
