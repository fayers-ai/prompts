"""Tests for the settings editor's sections."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from textual.widgets import Tree

from llm_prompts.config.edit import load_doc
from llm_prompts.config.settings import SECTIONS, SETTINGS
from llm_prompts.config.settings_app import SettingsApp

if TYPE_CHECKING:
    from pathlib import Path


def test_settings_are_grouped_into_sections(isolated_config_dir: Path) -> None:
    async def sections() -> dict[str, list[str]]:
        app = SettingsApp(load_doc())
        async with app.run_test():
            group = app.query_one(Tree).root.children[0]
            return {
                node.data.name: [leaf.data.name for leaf in node.children if leaf.data]
                for node in group.children
                if node.data and node.data.kind == "section"
            }

    found = asyncio.run(sections())
    assert list(found) == list(SECTIONS)
    assert sorted(key for keys in found.values() for key in keys) == sorted(
        f"{setting.table}.{setting.key}" for setting in SETTINGS
    )
    assert found["Code quality"] == [
        f"quality.{key}"
        for key in (
            "enabled",
            "agent_gate",
            "max_file_lines",
            "max_function_size",
            "max_complexity",
            "max_test_ratio",
            "min_test_ratio_lines",
        )
    ]
