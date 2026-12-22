from __future__ import annotations

import json
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from llm_prompts.config.claude.env import try_set_claude_code_env
from llm_prompts.install import main as install_main
from llm_prompts.tools.setup import config_path

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.platform_specific

_ENV_ON = {"CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"}


def _opt_in_to_code_mode() -> None:
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text("[session]\ncode_mode = true\n", "utf-8")


class TestSetClaudeCodeEnv:
    def _settings_path(self, home: Path) -> Path:
        return home / ".claude" / "settings.json"

    def test_creates_env_entry_in_missing_settings(self, isolated_home: Path) -> None:
        try_set_claude_code_env()

        data = json.loads(self._settings_path(isolated_home).read_text("utf-8"))
        assert data == {"env": _ENV_ON}

    def test_keeps_other_settings(self, isolated_home: Path) -> None:
        path = self._settings_path(isolated_home)
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps({"env": {"A": "b"}, "permissions": {"allow": ["x"]}}), "utf-8"
        )

        try_set_claude_code_env()

        data = json.loads(path.read_text("utf-8"))
        assert data["env"] == {"A": "b", **_ENV_ON}
        assert data["permissions"] == {"allow": ["x"]}

    def test_updates_the_target_of_a_symlinked_settings_file(
        self, isolated_home: Path
    ) -> None:
        target = isolated_home / "dotfiles" / "claude-settings.json"
        target.parent.mkdir()
        target.write_text(json.dumps({"model": "m"}), "utf-8")
        path = self._settings_path(isolated_home)
        path.parent.mkdir(parents=True)
        path.symlink_to(target)

        try_set_claude_code_env()

        assert path.is_symlink()
        assert json.loads(target.read_text("utf-8")) == {
            "model": "m",
            "env": _ENV_ON,
        }

    def test_warns_and_carries_on_when_the_settings_cannot_be_written(
        self, isolated_home: Path
    ) -> None:
        target = isolated_home / "dotfiles" / "claude-settings.json"
        target.parent.mkdir()
        target.write_text("{}", "utf-8")
        path = self._settings_path(isolated_home)
        path.parent.mkdir(parents=True)
        path.symlink_to(target)

        with (
            patch(
                "llm_prompts.config.claude.env.write_text_atomic",
                side_effect=PermissionError("read-only"),
            ),
            patch("llm_prompts.config.claude.env.log") as mock_log,
        ):
            try_set_claude_code_env()

        assert path.is_symlink()
        assert target.read_text("utf-8") == "{}"
        level, message = mock_log.call_args.args
        assert level == "warn"
        assert str(path) in message

    def test_keeps_a_value_the_user_set(self, isolated_home: Path) -> None:
        path = self._settings_path(isolated_home)
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps({"env": {"CLAUDE_CODE_ENABLE_TODO_TOOLS": "0"}}), "utf-8"
        )

        try_set_claude_code_env()

        assert json.loads(path.read_text("utf-8"))["env"] == {
            "CLAUDE_CODE_ENABLE_TODO_TOOLS": "0"
        }

    def test_sets_code_mode_only_when_the_config_opts_in(
        self, isolated_home: Path
    ) -> None:
        _opt_in_to_code_mode()

        try_set_claude_code_env()

        data = json.loads(self._settings_path(isolated_home).read_text("utf-8"))
        assert data["env"] == {**_ENV_ON, "CLAUDE_CODE_EXPERIMENTAL_CODE_MODE": "1"}


class TestInstallRendersWithTheClaudeCodeEnv:
    def test_first_install_renders_rules_gated_on_the_env_it_sets(
        self, isolated_home: Path, tmp_path: Path
    ) -> None:
        _opt_in_to_code_mode()
        overlay = tmp_path / "overlay"
        rule = overlay / "claude-code" / "rules" / "gated.md"
        rule.parent.mkdir(parents=True)
        rule.write_text(
            "---\nload_when: env:CLAUDE_CODE_EXPERIMENTAL_CODE_MODE\n---\n\n# Gated\n",
            "utf-8",
        )
        with (
            patch(
                "llm_prompts.install._discover_overlay_paths", return_value=[overlay]
            ),
            patch("llm_prompts.tools.plugins._load_plugins", return_value=[]),
        ):
            install_main(["claude-code"])

        rules = isolated_home / ".claude" / "rules" / "llm-prompts.md"
        assert "# Gated" in rules.read_text("utf-8")
