from __future__ import annotations

from cline_hooks.core.plugin import load_plugins

from llm_prompts.guards.tools.skill_guard import SkillGuardPlugin
from llm_prompts.guards.tools.tool_guards import ToolGuardsPlugin
from llm_prompts.guards.tools.tool_usage import ToolUsagePlugin


def test_prompts_plugins_replace_the_bundled_ones() -> None:
    plugins = load_plugins()
    for cls in (SkillGuardPlugin, ToolGuardsPlugin, ToolUsagePlugin):
        matches = [p for p in plugins if type(p).__name__ == cls.__name__]
        assert [type(p) for p in matches] == [cls]
