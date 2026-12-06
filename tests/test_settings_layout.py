"""Tests for the settings editor's layout."""

from __future__ import annotations

import asyncio
from pathlib import Path

from textual.color import Color
from textual.geometry import Size
from textual.widgets import Footer, Static, Tree

from llm_prompts.config.edit import load_doc
from llm_prompts.config.settings_app import ReviewScreen, SettingsApp

SIZE = Size(100, 40)


def test_the_editor_and_review_have_no_footer(isolated_config_dir: Path) -> None:
    async def check() -> None:
        app = SettingsApp(load_doc())
        async with app.run_test(size=SIZE) as pilot:
            help = app.query_one("#help", Static)
            assert not app.query(Footer)
            assert str(help.render()) == app.KEYS_HELP
            tree = app.query_one(Tree)
            stack = list(tree.root.children)
            while (
                node := stack.pop()
            ).data is None or node.data.name != "benchmark.jobs":
                stack.extend(node.children)
            tree.move_cursor(node)
            await pilot.press("enter")
            assert "esc cancels" in str(help.render())
            await pilot.press("escape", "ctrl+s")
            assert str(help.render()).endswith(app.KEYS_HELP)
            assert isinstance(app.screen, ReviewScreen)
            assert not app.screen.query(Footer)

    asyncio.run(check())


def test_the_editor_uses_the_terminal_default_colours(
    isolated_config_dir: Path,
) -> None:
    async def check() -> None:
        app = SettingsApp(load_doc())
        async with app.run_test(size=SIZE):
            for widget in (app.screen, app.query_one(Tree)):
                assert widget.background_colors[1] == Color.parse("ansi_default")
                assert widget.colors[3] == Color.parse("ansi_default")

    asyncio.run(check())
