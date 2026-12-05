"""Tests for the settings editor's inline layout."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from textual.geometry import Size
from textual.widgets import Footer, Static

from llm_prompts.config_edit import load_doc
from llm_prompts.settings_app import ReviewScreen, SettingsApp

INLINE_ROWS = 20


def test_the_editor_and_review_are_inline_without_a_footer(
    isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(SettingsApp, "is_inline", True)

    async def check() -> None:
        app = SettingsApp(load_doc())
        async with app.run_test(size=(100, 40)) as pilot:
            assert not app.query(Footer)
            assert app.screen._get_inline_height(Size(100, 40)) <= INLINE_ROWS
            assert str(app.query_one("#help", Static).render()) == app.KEYS_HELP
            await pilot.press("enter", "ctrl+s")
            assert isinstance(app.screen, ReviewScreen)
            assert not app.screen.query(Footer)
            assert app.screen._get_inline_height(Size(100, 40)) <= INLINE_ROWS

    asyncio.run(check())
