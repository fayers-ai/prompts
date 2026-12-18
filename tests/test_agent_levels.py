from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from llm_prompts.install import main as install_main


@pytest.mark.usefixtures("core_tree")
def test_no_level_alias_repeats_a_variant(tmp_path: Path) -> None:
    with (
        patch("llm_prompts.install.Path.home", return_value=tmp_path),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[]),
    ):
        install_main(["claude-code"])

    agents = tmp_path / ".claude" / "agents"
    assert (agents / "coordinator-opus-high.md").is_file()
    assert not (agents / "coordinator-deep.md").exists()
