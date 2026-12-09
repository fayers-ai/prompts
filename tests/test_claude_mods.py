"""The ``claude.mods`` setting, on by default, installs the ``fai`` mods plugin into Claude Code."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import pytest

from llm_prompts.install import (
    _claude_version,
    _install_claude_mods,
    main as install_main,
)

pytestmark = pytest.mark.usefixtures("bare_tree")


def _install(
    home: Path, manifest: Path, version: tuple[int, ...] | None = (2, 1, 336)
) -> None:
    """Install for claude-code into a fake home, with ``claude --version`` reporting ``version``."""
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install._claude_version", return_value=version),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[]),
        patch("llm_prompts.render.manifest.manifest_path", return_value=manifest),
        patch("llm_prompts.install._running_as_installed_tool", return_value=True),
    ):
        install_main(["claude-code"])


def test_mods_setting_installs_the_fai_plugin_by_default_and_removes_it_when_off(
    tmp_path: Path,
    isolated_config_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = tmp_path / "home"
    manifest = tmp_path / "installed.json"
    plugin = home / ".claude" / "skills" / "fai"
    config = isolated_config_dir / "config.toml"

    _install(home, manifest, version=None)
    assert not plugin.exists()
    assert "Skipped mods" not in capsys.readouterr().err

    _install(home, manifest, version=(2, 1, 286))
    assert not plugin.exists()
    assert (
        "Skipped mods: Claude Code 2.1.287 or newer is required, found 2.1.286"
        in capsys.readouterr().err
    )

    _install(home, manifest)
    assert (
        json.loads((plugin / ".claude-plugin" / "plugin.json").read_text())["name"]
        == "fai"
    )
    core = Path(__file__).parents[1] / "src/llm_prompts/prompts/pi/extensions/core"
    assert (plugin / "core" / "asks.js").read_bytes() == (core / "asks.js").read_bytes()
    assert (
        str(plugin)
        in json.loads(manifest.read_text())["agents"]["claude-code"]["files"]
    )

    config.write_text("[claude]\nmods = false\n")
    _install(home, manifest)
    assert not plugin.exists()


def test_mods_install_leaves_a_skill_of_the_same_name_alone(tmp_path: Path) -> None:
    skills = tmp_path / "skills"
    skill = skills / "fai" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("a skill")
    mods = Path(__file__).parents[1] / "src/llm_prompts/prompts/claude-code/mods"
    core = Path(__file__).parents[1] / "src/llm_prompts/prompts/pi/extensions/core"

    with patch("llm_prompts.install._claude_version", return_value=(2, 1, 336)):
        installed = _install_claude_mods(
            [mods], skills, {str(skill.parent)}, core, {"fai"}
        )

    assert installed == set()
    assert skill.read_text() == "a skill"


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [
        ("2.1.336 (Claude Code)\n", (2, 1, 336)),
        ("claude 2.1.339.1926 (Vendor build of Claude Code, channel head)\n", (2, 1, 339)),
    ],
)
def test_claude_version_reads_a_version_anywhere_in_the_output(
    stdout: str, expected: tuple[int, ...]
) -> None:
    with (
        patch("llm_prompts.install.shutil.which", return_value="/bin/claude"),
        patch(
            "llm_prompts.install.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, stdout, ""),
        ),
    ):
        assert _claude_version() == expected


def test_claude_version_warns_when_the_output_has_no_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with (
        patch("llm_prompts.install.shutil.which", return_value="/bin/claude"),
        patch(
            "llm_prompts.install.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, "unknown\n", ""),
        ),
    ):
        assert _claude_version() is None
    assert "Could not read the Claude Code version" in capsys.readouterr().err
