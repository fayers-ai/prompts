"""Tests for the settings editor's sections."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from textual.widgets import Tree

from llm_prompts.config.edit import load_doc
from llm_prompts.config.settings import SECTIONS, SETTINGS
from llm_prompts.config.settings_app import Item, SettingsApp
from llm_prompts.config.tool_settings import Tool, scalar_settings

if TYPE_CHECKING:
    from pathlib import Path

    from textual.widgets.tree import TreeNode


def test_settings_are_grouped_into_sections(isolated_config_dir: Path) -> None:
    async def sections() -> dict[str, list[str]]:
        app = SettingsApp(load_doc())
        async with app.run_test():
            group = app.query_one(Tree).root.children[0]

            def leaves(node: TreeNode[Item]) -> list[str]:
                out: list[str] = []
                for child in node.children:
                    if child.data and child.data.kind == "section":
                        out.extend(leaves(child))
                    elif child.data:
                        out.append(child.data.name)
                return out

            return {
                node.data.name: leaves(node)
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


def test_a_tools_nested_table_is_its_own_section(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    schema = {
        "properties": {
            "enabled": {"type": "boolean"},
            "dream": {"$ref": "#/$defs/Dream"},
        },
        "$defs": {"Dream": {"properties": {"keep": {"type": "integer"}}}},
    }
    tool = Tool("hooks", tmp_path / "config.toml", scalar_settings(schema))

    async def lines() -> list[tuple[str, list[str]]]:
        app = SettingsApp(load_doc(), [tool])
        async with app.run_test():
            group = app.query_one(Tree).root.children[1]
            return [
                (
                    node.data.name,
                    [leaf.data.name for leaf in node.children if leaf.data],
                )
                for node in group.children
                if node.data and node.data.name
            ]

    assert asyncio.run(lines()) == [("enabled", []), ("dream", ["keep"])]


def test_memory_settings_have_their_own_section(isolated_config_dir: Path) -> None:
    assert SECTIONS["Memory"] == ("memory",)
    assert "memory" not in SECTIONS["General"]


def test_only_the_cline_hooks_and_mcp_memory_tools_start_open(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    tools = [
        Tool(name, tmp_path / f"{name}.toml", ())
        for name in ("cline-hooks", "mcp-memory", "other")
    ]

    async def opened() -> dict[str, bool]:
        app = SettingsApp(load_doc(), tools)
        async with app.run_test():
            return {
                node.data.name: node.is_expanded
                for node in app.query_one(Tree).root.children
                if node.data
            }

    assert asyncio.run(opened()) == {
        "llm-prompts": True,
        "cline-hooks": True,
        "mcp-memory": True,
        "other": False,
    }
