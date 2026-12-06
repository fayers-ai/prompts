"""Tests for list settings in the settings editor."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from textual.widgets import Tree

from llm_prompts.config.edit import load_doc
from llm_prompts.config.settings_app import SettingsApp
from llm_prompts.config.tool_settings import Tool, scalar_settings

if TYPE_CHECKING:
    from pathlib import Path


def test_a_saved_empty_list_shows_as_an_empty_array_not_the_default(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    tool_file = tmp_path / "config.toml"
    tool_file.write_text("markers = []\n", encoding="utf-8")
    schema = {"default": ["x"], "items": {"type": "string"}, "type": "array"}
    settings = scalar_settings({"properties": {"markers": schema}})
    tool = Tool("hooks", tool_file, settings)

    async def labels() -> list[str]:
        app = SettingsApp(load_doc(), [tool])
        async with app.run_test():
            stack = list(app.query_one(Tree).root.children)
            seen = []
            while stack:
                node = stack.pop(0)
                seen.append(str(node.label))
                stack.extend(node.children)
            return seen

    (label,) = [label for label in asyncio.run(labels()) if "markers" in label]
    assert label.split() == ["markers", "[]"]
