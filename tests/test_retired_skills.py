from pathlib import Path
from unittest.mock import patch

import pytest

from llm_prompts.install import main as install_main


class TestRetiredSkillPrune:
    @pytest.mark.parametrize("trusted", [True, False])
    def test_removes_retired_skill_dir_missing_from_manifest(
        self, tmp_path: Path, trusted: bool
    ) -> None:
        home = tmp_path / "home"
        retired = home / ".claude" / "skills" / "git-tidy"
        retired.mkdir(parents=True)
        (retired / "SKILL.md").write_text("old", encoding="utf-8")
        with (
            patch("llm_prompts.install.Path.home", return_value=home),
            patch("llm_prompts.install._discover_overlay_paths", return_value=[]),
            patch(
                "llm_prompts.install._running_as_installed_tool",
                return_value=trusted,
            ),
        ):
            install_main(["claude-code"])

        assert not retired.exists()
