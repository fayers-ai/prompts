from __future__ import annotations

from cline_hooks.core.plugin import load_plugins

from llm_prompts.guards.shell.rules.command_rules import CommandRulesPlugin


def test_prompts_command_rules_plugin_replaces_the_bundled_one() -> None:
    matches = [
        p for p in load_plugins() if type(p).__name__ == CommandRulesPlugin.__name__
    ]
    assert [type(p) for p in matches] == [CommandRulesPlugin]
