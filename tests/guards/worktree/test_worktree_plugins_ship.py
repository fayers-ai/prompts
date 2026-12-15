from __future__ import annotations

from cline_hooks.core.plugin import load_plugins

from llm_prompts.guards.worktree.agent_worktree import AgentWorktreePlugin
from llm_prompts.guards.worktree.checkout_lock import CheckoutLockPlugin
from llm_prompts.guards.worktree.fixup_guard import FixupGuardPlugin
from llm_prompts.guards.worktree.fork_guard import ForkGuardPlugin


def test_prompts_plugins_replace_the_bundled_ones() -> None:
    plugins = load_plugins()
    for cls in (
        AgentWorktreePlugin,
        CheckoutLockPlugin,
        ForkGuardPlugin,
        FixupGuardPlugin,
    ):
        matches = [p for p in plugins if type(p).__name__ == cls.__name__]
        assert [type(p) for p in matches] == [cls]
