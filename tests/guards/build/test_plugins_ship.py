from __future__ import annotations

from cline_hooks.core.plugin import load_plugins

from llm_prompts.guards.build.redirect import BuildRedirectPlugin
from llm_prompts.guards.build.tools import BuildToolsPlugin


def test_prompts_build_plugins_replace_the_bundled_ones() -> None:
    plugins = load_plugins()
    for cls in (BuildRedirectPlugin, BuildToolsPlugin):
        matches = [p for p in plugins if type(p).__name__ == cls.__name__]
        assert [type(p) for p in matches] == [cls]
