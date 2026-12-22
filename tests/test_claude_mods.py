"""The ``mods.enabled`` setting, on by default, installs the ``fai`` mods plugin into Claude Code."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
import pytest

from llm_prompts.install import (
    _cli_version,
    _install_claude_mods,
    main as install_main,
)

if TYPE_CHECKING:
    from conftest import FakeSubprocess

pytestmark = pytest.mark.usefixtures("bare_tree")


def _install(
    home: Path, manifest: Path, version: tuple[int, ...] | None = (2, 1, 336)
) -> None:
    """Install for claude-code into a fake home, with ``claude --version`` reporting ``version``."""
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install._cli_version", return_value=version),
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

    config.write_text("[mods]\nenabled = false\n")
    _install(home, manifest)
    assert not plugin.exists()


def test_mods_install_writes_the_watcher_config_with_claude_models(
    tmp_path: Path, isolated_config_dir: Path
) -> None:
    home = tmp_path / "home"
    watchers = home / ".claude" / "skills" / "fai" / "watchers.json"
    (isolated_config_dir / "config.toml").write_text(
        '[memory]\nwatcher = true\nwatcher_model = "p/cheap"\nwatcher_budget_usd = 1\n'
        '[[watcher.custom]]\nname = "forgetting"\nmodel = "p/cheap"\n'
        '[watcher.custom.flags]\nforgot = "a forgotten instruction."\n'
        '[[watcher.custom]]\nname = "tools"\nclaude_model = "claude-sonnet-5"\n'
        '[watcher.custom.flags]\nslow = "a slow tool."\n'
        '[[watcher.custom]]\nname = "linker"\ntools = ["mcp__memory__search_nodes"]\nafter = "memory"\n'
        '[watcher.custom.flags]\nlinked = "a link."\n'
        '[[watcher.custom]]\nname = "guard"\nbefore = ["Bash"]\n'
        '[watcher.custom.flags]\nrisky = "a risky call."\n'
        '[work]\nown_repos = ["github.com/acme/app"]\nmax_in_flight = 2\n'
        '[watcher]\nwork = true\nwork_model = "p/cheap"\n'
        "[maintenance]\nenabled = true\n"
    )

    _install(home, tmp_path / "installed.json")

    values = json.loads(watchers.read_text())
    assert values["ownRepos"] == ["github.com/acme/app"]
    assert values["maxWork"] == 2
    assert values["maintenance"] is True
    assert values["memoryWatcher"] is True
    assert values["memoryWatcherModel"] == "haiku"
    assert values["memoryWatcherBudgetUsd"] == 1
    assert values["workWatcher"] is True
    assert values["workWatcherModel"] == "haiku"
    assert "workWatcherDryRun" not in values
    assert values["workWatcherFlags"] == {
        "overlap_issue": "link the issue",
        "overlap_fork": "reuse the fork",
        "overlap_task": "resume the memory task",
    }
    assert [(each["name"], each["model"]) for each in values["watchers"]] == [
        ("forgetting", "haiku"),
        ("tools", "claude-sonnet-5"),
        ("linker", "haiku"),
        ("guard", "haiku"),
    ]
    assert values["watchers"][3]["before"] == ["Bash"]
    assert "maintenanceWatcher" not in values


def test_mods_install_writes_the_agreeability_watcher_with_a_claude_model(
    tmp_path: Path, isolated_config_dir: Path
) -> None:
    home = tmp_path / "home"
    watchers = home / ".claude" / "skills" / "fai" / "watchers.json"
    (isolated_config_dir / "config.toml").write_text(
        '[watcher]\nagreeability = true\nagreeability_model = "p/cheap"\nagreeability_budget_usd = 2\n'
    )

    _install(home, tmp_path / "installed.json")

    values = json.loads(watchers.read_text())
    assert values["agreeabilityWatcher"] is True
    assert values["agreeabilityWatcherModel"] == "haiku"
    assert values["agreeabilityWatcherBudgetUsd"] == 2


def test_mods_install_writes_the_yappiness_watcher_with_a_claude_model(
    tmp_path: Path, isolated_config_dir: Path
) -> None:
    home = tmp_path / "home"
    watchers = home / ".claude" / "skills" / "fai" / "watchers.json"
    (isolated_config_dir / "config.toml").write_text(
        '[watcher]\nyappiness = true\nyappiness_model = "p/cheap"\nyappiness_budget_usd = 2\n'
    )

    _install(home, tmp_path / "installed.json")

    values = json.loads(watchers.read_text())
    assert values["yappinessWatcher"] is True
    assert values["yappinessWatcherModel"] == "haiku"
    assert values["yappinessWatcherBudgetUsd"] == 2


def test_mods_install_leaves_a_skill_of_the_same_name_alone(tmp_path: Path) -> None:
    skills = tmp_path / "skills"
    skill = skills / "fai" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("a skill")
    mods = Path(__file__).parents[1] / "src/llm_prompts/prompts/claude-code/mods"
    core = Path(__file__).parents[1] / "src/llm_prompts/prompts/pi/extensions/core"

    with patch("llm_prompts.install._cli_version", return_value=(2, 1, 336)):
        installed = _install_claude_mods(
            ClaudeCode, [mods], skills, {str(skill.parent)}, core, {"fai"}, True
        )

    assert installed == set()
    assert skill.read_text() == "a skill"


def test_cli_version_reads_a_version_after_a_prefix(
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on_match(
        lambda argv: argv[1:] == ["--version"],
        stdout="claude 2.1.339.1926 (Vendor build of Claude Code, channel head)\n",
    )
    with patch(
        "llm_prompts.install.shutil.which",
        return_value=f"/bin/{ClaudeCode.cli().binary}",
    ):
        assert _cli_version(ClaudeCode) == (2, 1, 339)


def test_cli_version_warns_when_the_output_has_no_version(
    fake_subprocess: FakeSubprocess, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_subprocess.on_match(lambda argv: argv[1:] == ["--version"], stdout="unknown\n")
    with patch(
        "llm_prompts.install.shutil.which",
        return_value=f"/bin/{ClaudeCode.cli().binary}",
    ):
        assert _cli_version(ClaudeCode) is None
    assert "Could not read the Claude Code version" in capsys.readouterr().err


@pytest.mark.real_io
def test_overlay_watcher_sources_merge_into_both_installs(
    tmp_path: Path, isolated_config_dir: Path
) -> None:
    home = tmp_path / "home"
    overlays = [tmp_path / "first", tmp_path / "second"]
    for overlay, text in zip(overlays, ("first", "second"), strict=True):
        (overlay / "watcher-sources").mkdir(parents=True)
        (overlay / "watcher-sources/tickets.js").write_text(f"// {text}")
    (overlays[0] / "watcher-sources/other.js").write_text("globalThis.loaded = true")
    (overlays[0] / "watcher-sources/broken.js").write_text("throw new Error('boom')")

    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install._cli_version", return_value=(2, 1, 336)),
        patch("llm_prompts.install._discover_overlay_paths", return_value=overlays),
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
        patch("llm_prompts.install._running_as_installed_tool", return_value=True),
    ):
        install_main(["claude-code", "pi"])

    cores = [home / ".claude/skills/fai/core", *home.glob(".pi/agent/extensions/core")]
    assert len(cores) == 2
    for core in cores:
        assert (core / "watcher-sources/tickets.js").read_text() == "// second"
        result = subprocess.run(
            [  # ruff: ignore[start-process-with-partial-path]
                "node",
                "--input-type=module",
                "-e",
                "await import(process.argv[1]); console.log(globalThis.loaded)",
                str(core / "watcher-sources/index.js"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.stdout.strip() == "true"
        assert "watcher source broken.js skipped" in result.stderr


def test_mods_install_writes_the_reply_wording_checks(
    tmp_path: Path, isolated_config_dir: Path
) -> None:
    home = tmp_path / "home"

    _install(home, tmp_path / "installed.json")

    checks = json.loads(
        (home / ".claude" / "skills" / "fai" / "prompt-lint.json").read_text()
    )
    assert checks["semicolon"]["pattern"]


def test_a_claude_code_install_drops_tracked_projects(
    tmp_path: Path, isolated_config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = isolated_config_dir / "config.toml"
    config.write_text('[work]\ntracked_projects = ["acme"]\n', encoding="utf-8")

    _install(tmp_path / "home", tmp_path / "installed.json")

    assert "tracked_projects" not in config.read_text("utf-8")
    assert "not in work.own_repos: acme." in capsys.readouterr().err
