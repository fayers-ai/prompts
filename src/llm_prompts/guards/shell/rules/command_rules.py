from __future__ import annotations

from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import HookResult
from cline_hooks.core.shared.specs import CommandRulesSpec
from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers.commands import CommandRule

from llm_prompts.guards.gate import ShellGuard
from llm_prompts.guards.shell.nodes import rule_block

if TYPE_CHECKING:
    import logging

_RULES = [
    CommandRule(
        command="rm",
        blocked_flags=frozenset({"-f", "--force"}),
        message="rm -f is not allowed. MUST drop -f (rm, or rm -r for a directory).",
    ),
]


class CommandRulesPlugin(ShellGuard):
    """Blocks `rm -f`, with the step named in the first line."""

    hookspecs = CommandRulesSpec
    # At base the rules ran in the hook handler, where a raising validator crashed
    # the hook and so did not let the call through. Keep that: block, not skip.
    fails_closed = True

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Block a shell call whose step breaks a command rule, naming the step and saying nothing ran.

        Returns:
            The block, or None where no step breaks a rule.
        """
        if hook_name != PluginScope.PRE_SHELL:
            return None
        block = rule_block(cast("str", kwargs.get("command") or ""), _RULES)
        return HookResult(block=block) if block else None
