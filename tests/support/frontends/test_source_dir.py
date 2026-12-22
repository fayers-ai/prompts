"""Tests for frontends.source_dir."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts import frontends
from support.frontends import new_frontend

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_source_dir_is_the_frontend_name_under_root(tmp_path: Path) -> None:
    assert frontends.source_dir(tmp_path, Pi) == tmp_path / Pi.name


def test_every_listed_frontend_gets_its_own_folder(tmp_path: Path) -> None:
    results = [
        frontends.source_dir(tmp_path, frontends.get(name))
        for name in frontends.names()
    ]
    assert results == [tmp_path / name for name in frontends.names()]
    assert len(set(results)) == len(results)


def test_new_frontend_copy_gets_a_folder_named_after_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch)
    assert copy.name != Pi.name
    assert frontends.source_dir(tmp_path, copy) == tmp_path / copy.name


def test_overlay_root_result_is_a_child_of_the_overlay(tmp_path: Path) -> None:
    overlay = tmp_path / "overlay"
    assert frontends.source_dir(overlay, Pi).parent == overlay


def test_missing_folder_is_returned_and_not_created(tmp_path: Path) -> None:
    result = frontends.source_dir(tmp_path, Pi)
    assert not result.exists()
    assert list(tmp_path.iterdir()) == []
