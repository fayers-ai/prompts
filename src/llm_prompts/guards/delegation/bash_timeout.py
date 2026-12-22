from __future__ import annotations

from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult, HooksPlugin
from cline_hooks.core.vocabulary import SHELL_TOOLS, CanonicalHook
from cline_hooks.plugin_api import PreToolUseKwargs
from fai_core import FrontendCapability

from llm_prompts import frontends
from llm_prompts.guards.gate import session_frontend

if TYPE_CHECKING:
    import logging

DEFAULT_BASH_TIMEOUT_SECONDS = 900


class BashTimeoutPlugin(HooksPlugin):
    """Bundled plugin giving a bash call with no timeout a default one."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Return the default timeout for a bash call that has none.

        Returns:
            A HookResult carrying the timeout, or None.
        """
        frontend = frontends.load().get(session_frontend())
        if (
            hook_name != CanonicalHook.PRE_TOOL_USE
            or frontend is None
            or not frontend.has(FrontendCapability.SHELL_NO_DEFAULT_TIMEOUT)
        ):
            return None
        call = PreToolUseKwargs.build(kwargs)
        if (
            call.tool_name not in SHELL_TOOLS
            or call.parameters.get("timeout") is not None
        ):
            return None
        return HookResult(
            updated_input={**call.parameters, "timeout": DEFAULT_BASH_TIMEOUT_SECONDS}
        )
