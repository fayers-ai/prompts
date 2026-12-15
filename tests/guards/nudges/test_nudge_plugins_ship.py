from cline_hooks.core.plugin import load_plugins

from llm_prompts.guards.nudges.nudges import NudgesPlugin
from llm_prompts.guards.nudges.persistence import PersistencePlugin
from llm_prompts.guards.nudges.tracking import TrackingPlugin


def test_prompts_nudge_plugins_replace_the_bundled_ones() -> None:
    plugins = load_plugins()
    for cls in (NudgesPlugin, TrackingPlugin, PersistencePlugin):
        matches = [p for p in plugins if type(p).__name__ == cls.__name__]
        assert [type(p) for p in matches] == [cls]
