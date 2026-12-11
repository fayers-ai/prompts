"""Overlay discovery gives the same set from any env."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from llm_prompts import install

if TYPE_CHECKING:
    from pathlib import Path


def test_overlay_in_installed_env_is_found_from_an_env_without_it(
    tmp_path: Path,
) -> None:
    overlay = tmp_path / "prompts"
    overlay.mkdir()
    with (
        patch("importlib.metadata.entry_points", return_value=[]),
        patch("llm_prompts.config.file.config_path", return_value=tmp_path),
        patch.object(install, "_installed_overlay_paths", return_value=[overlay]),
    ):
        assert install._discover_overlay_paths(quiet=True) == [overlay]
