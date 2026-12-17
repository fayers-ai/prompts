from __future__ import annotations

from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult, HooksPlugin, is_subagent
from cline_hooks.core.vocabulary import SHELL_TOOLS, PluginScope
from cline_hooks.handlers.commands import parse_command
from cline_hooks.plugin_api import PreShellKwargs, extract_commands
from fai_core.definitions.signal.notifiers.herdr import Herdr

if TYPE_CHECKING:
    import logging

_BLOCK = (
    "A cross-session exchange belongs to the main thread. "
    "A delegate MUST report back to its lead and MUST NOT message a peer session."
)


def _is_peer_send(tokens: list[str]) -> bool:
    """Return whether a command, given as name and words, messages a peer."""
    if tokens[:3] == [Herdr.name, "agent", "prompt"]:
        return True
    return tokens[:2] == ["hc", "send"]


def _sends_to_peer(command: str) -> bool:
    """Return whether a shell command line sends a message to a peer session."""
    try:
        parsed = extract_commands(parse_command(command))
    except Exception:
        return False
    return any(_is_peer_send([part.name, *part.words]) for part in parsed)


class DelegatePeerGuardPlugin(HooksPlugin):
    """Bundled plugin that blocks a delegate from messaging a peer session."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Block a delegate's message to a peer session.

        Returns:
            A blocking HookResult, or None.
        """
        if hook_name != PluginScope.PRE_SHELL or not is_subagent(kwargs):
            return None
        call = PreShellKwargs.build(kwargs)
        if call.tool_name not in SHELL_TOOLS or not _sends_to_peer(call.command):
            return None
        logger.debug("Blocked a delegate's message to a peer session")
        return HookResult(block=_BLOCK)
