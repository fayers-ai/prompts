from __future__ import annotations

from cline_hooks.core.plugin import load_plugins

from llm_prompts.guards.delegation.bash_timeout import BashTimeoutPlugin
from llm_prompts.guards.delegation.delegate_peer_guard import DelegatePeerGuardPlugin
from llm_prompts.guards.delegation.delegation import DelegationPlugin
from llm_prompts.guards.delegation.fork_watch import ForkWatchPlugin


def test_prompts_plugins_replace_the_bundled_ones() -> None:
    plugins = load_plugins()
    for cls in (
        BashTimeoutPlugin,
        DelegatePeerGuardPlugin,
        DelegationPlugin,
        ForkWatchPlugin,
    ):
        matches = [p for p in plugins if type(p).__name__ == cls.__name__]
        assert [type(p) for p in matches] == [cls]
