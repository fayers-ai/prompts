from __future__ import annotations

from cline_hooks.core.plugin import load_plugins

from llm_prompts.guards.worktree.checkout_lock import CheckoutLockPlugin


def test_prompts_checkout_lock_plugin_replaces_the_bundled_one() -> None:
    matches = [
        p for p in load_plugins() if type(p).__name__ == CheckoutLockPlugin.__name__
    ]
    assert [type(p) for p in matches] == [CheckoutLockPlugin]
