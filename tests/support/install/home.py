"""Run an install into a temporary home."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from llm_prompts.install import main as install_main

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend
    import pytest


def install_into(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frontend: type[Frontend],
    home: Path,
    overlays: list[Path],
) -> None:
    """Install ``frontend`` into ``home``, with ``overlays`` and no tools on PATH."""
    if frontend.base_dir_env:
        monkeypatch.delenv(frontend.base_dir_env, raising=False)
    with (
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install.shutil.which", return_value=None),
        patch("llm_prompts.install._discover_overlay_paths", return_value=overlays),
    ):
        install_main([frontend.name])
