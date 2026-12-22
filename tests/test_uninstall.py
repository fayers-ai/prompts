"""Tests for the uninstall teardown functions in install.py."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from conftest import FakeSubprocess
from support.frontends import new_frontend

from llm_prompts.cli import main
from llm_prompts.install import (
    _disallow_update_claude_code,
    _kiro_resources,
    _pi_agent_dir,
    _remove_cline_symlinks,
    _remove_manifest_files,
    _unpatch_kiro_agent_config,
    try_install_memory_for,
    uninstall,
)
from llm_prompts.install import main as install_main
from llm_prompts.install.claude_statusline import (
    install_claude_statusline,
    remove_claude_statusline,
)
from llm_prompts.tools.unit.stale import reset_checked
from llm_prompts.render.manifest import read_manifest, write_manifest

pytestmark = pytest.mark.platform_specific


class TestRemoveManifestFiles:
    def test_removes_files_and_directory(self, tmp_path: Path) -> None:
        f1 = tmp_path / "a.md"
        f1.write_text("x", encoding="utf-8")
        d1 = tmp_path / "skills" / "foo"
        d1.mkdir(parents=True)
        (d1 / "SKILL.md").write_text("y", encoding="utf-8")

        _remove_manifest_files("kiro", [str(f1), str(d1)])

        assert not f1.exists()
        assert not d1.exists()

    def test_nonexistent_path_is_noop(self, tmp_path: Path) -> None:
        _remove_manifest_files("kiro", [str(tmp_path / "gone.md")])

        assert list(tmp_path.iterdir()) == []


class TestRemoveClineSymlinks:
    def test_removes_symlinks(self, tmp_path: Path) -> None:
        home = tmp_path / "home"
        real = tmp_path / "real"
        real.mkdir()
        with patch("llm_prompts.install.Path.home", return_value=home):
            from llm_prompts.install import _get_cline_symlinks

            symlinks = _get_cline_symlinks()
            for dest in symlinks:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.symlink_to(real)

            _remove_cline_symlinks()

            for dest in symlinks:
                assert not dest.exists()
                assert not dest.is_symlink()

    def test_leaves_real_directory_untouched(self, tmp_path: Path) -> None:
        home = tmp_path / "home"
        with patch("llm_prompts.install.Path.home", return_value=home):
            from llm_prompts.install import _get_cline_symlinks

            rules_dest = _get_cline_symlinks()[0]
            rules_dest.mkdir(parents=True)
            (rules_dest / "keep.md").write_text("mine", encoding="utf-8")

            _remove_cline_symlinks()

            assert rules_dest.is_dir()
            assert (rules_dest / "keep.md").exists()


class TestUnpatchKiroAgentConfig:
    def test_removes_only_kiro_resources(self, tmp_path: Path) -> None:
        home = tmp_path / "home"
        with patch("llm_prompts.install.Path.home", return_value=home):
            resources = _kiro_resources(Kiro)
            config_path = tmp_path / "agent.json"
            config_path.write_text(
                json.dumps({"resources": [*resources, "file:///other.md"]}),
                encoding="utf-8",
            )

            _unpatch_kiro_agent_config(Kiro, str(config_path))

            data = json.loads(config_path.read_text(encoding="utf-8"))
            assert data["resources"] == ["file:///other.md"]

    def test_missing_file_is_noop(self, tmp_path: Path) -> None:
        _unpatch_kiro_agent_config(Kiro, str(tmp_path / "gone.json"))

        assert list(tmp_path.iterdir()) == []


class TestDisallowUpdateClaudeCode:
    def _write_settings(self, home: Path, allow: list[str]) -> Path:
        settings_path = home / ".claude" / "settings.json"
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(
            json.dumps({"permissions": {"allow": allow}}), encoding="utf-8"
        )
        return settings_path

    def test_removes_rule_keeps_others(self, tmp_path: Path) -> None:
        home = tmp_path / "home"
        with patch("llm_prompts.install.Path.home", return_value=home):
            settings_path = self._write_settings(
                home, ["Bash(fai-prompts update *)", "Bash(ls *)"]
            )

            _disallow_update_claude_code()

            data = json.loads(settings_path.read_text(encoding="utf-8"))
            assert data["permissions"]["allow"] == ["Bash(ls *)"]

    def test_missing_settings_is_noop(self, tmp_path: Path) -> None:
        home = tmp_path / "home"
        with patch("llm_prompts.install.Path.home", return_value=home):
            _disallow_update_claude_code()

        assert not home.exists()

    def test_rule_absent_is_noop(self, tmp_path: Path) -> None:
        home = tmp_path / "home"
        with patch("llm_prompts.install.Path.home", return_value=home):
            settings_path = self._write_settings(home, ["Bash(ls *)"])

            _disallow_update_claude_code()

            data = json.loads(settings_path.read_text(encoding="utf-8"))
            assert data["permissions"]["allow"] == ["Bash(ls *)"]


@pytest.fixture
def installed_home(tmp_path: Path, synthetic_prompts: Path) -> Iterator[Path]:
    """Run `install claude-code` into a fake home with overlays/manifest redirected."""
    home = tmp_path / "home"
    home.mkdir()
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[]),
    ):
        install_main(["claude-code"])
        yield home


class TestUninstallEndToEnd:
    def test_uninstall_single_agent_removes_files_and_manifest(
        self, installed_home: Path, tmp_path: Path
    ) -> None:
        with (
            patch("llm_prompts.install.Path.home", return_value=installed_home),
        ):
            entry = read_manifest()["claude-code"]
            assert entry["files"]
            assert all(Path(f).exists() for f in entry["files"])

            uninstall(["claude-code"])

            assert "claude-code" not in read_manifest()
            assert all(not Path(f).exists() for f in entry["files"])

    def test_uninstall_not_installed_warns_and_preserves_others(
        self, tmp_path: Path
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        with (
            patch("llm_prompts.install.Path.home", return_value=home),
        ):
            write_manifest("kiro", [str(home / "keep.md")])

            uninstall(["codex"])

            assert "kiro" in read_manifest()

    def test_uninstall_all_removes_every_agent(self, tmp_path: Path) -> None:
        home = tmp_path / "home"
        home.mkdir()
        with (
            patch("llm_prompts.install.Path.home", return_value=home),
        ):
            write_manifest("kiro", [])
            write_manifest("codex", [])

            uninstall(None)

            assert read_manifest() == {}


class TestUninstallRemovedAgents:
    def test_cli_accepts_a_removed_agent(self) -> None:
        with (
            patch("sys.argv", ["llm-prompts", "uninstall", "cline"]),
            patch("llm_prompts.install.uninstall") as mock_uninstall,
        ):
            main()

        mock_uninstall.assert_called_once_with(["cline"], verbose=False)


_TEARDOWN_HELP = "--agent AGENT --keep-service --kiro-agent-config PATH"


@pytest.fixture
def companion_tools(
    fake_subprocess: FakeSubprocess, real_teardown: None
) -> Iterator[FakeSubprocess]:
    """Route the `fai-hooks` and `mcp-memory` calls to fake_subprocess, with a scoped memory teardown."""
    fake_subprocess.on("fai-memory", "teardown", "--help", stdout=_TEARDOWN_HELP)
    with patch("llm_prompts.install.user_binary", side_effect=lambda name: name):
        yield fake_subprocess


def _teardown_calls(fake: FakeSubprocess) -> list[str]:
    return [
        " ".join(argv)
        for argv in fake.commands
        if "--help" not in argv and argv[1] in ("uninstall", "teardown")
    ]


@pytest.fixture(autouse=True)
def _fresh_unit_check() -> None:
    reset_checked()


def _install_memory(service_exists: bool, *agents: str) -> None:
    with patch(
        "llm_prompts.install._memory_service_exists", return_value=service_exists
    ):
        for agent in agents:
            write_manifest(agent, [])
            try_install_memory_for({"claude-code": ClaudeCode, "pi": Pi}[agent])


class TestUninstallCompanionTools:
    def test_tears_down_what_install_set_up_with_the_last_agent(
        self,
        companion_tools: FakeSubprocess,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        configs = [str(tmp_path / "one.json"), str(tmp_path / "two.json")]
        copy = new_frontend(monkeypatch, like=Kiro)
        _install_memory(False, "claude-code")
        for name, config in zip(("kiro", copy.name), configs, strict=True):
            write_manifest(name, [], agent_config=config)
            try_install_memory_for(Kiro, config)

        uninstall(None)

        assert _teardown_calls(companion_tools) == [
            "fai-hooks uninstall claude-code",
            f"fai-hooks uninstall kiro {configs[0]}",
            f"fai-hooks uninstall {copy.name} {configs[1]}",
            (
                "fai-memory teardown --agent claude-code --agent kiro"
                f" --kiro-agent-config {configs[0]} --kiro-agent-config {configs[1]}"
            ),
        ]

    def test_keeps_a_service_that_existed_before_install(
        self, companion_tools: FakeSubprocess
    ) -> None:
        _install_memory(True, "claude-code")

        uninstall(None)

        assert _teardown_calls(companion_tools)[-1] == (
            "fai-memory teardown --agent claude-code --keep-service"
        )

    def test_keeps_the_service_while_a_memory_agent_stays_installed(
        self, companion_tools: FakeSubprocess
    ) -> None:
        _install_memory(False, "claude-code", "pi")

        uninstall(["claude-code"])

        assert _teardown_calls(companion_tools) == [
            "fai-hooks uninstall claude-code",
            "fai-memory teardown --agent claude-code --keep-service",
        ]

    def test_runs_the_pi_hook_teardown_against_the_pi_agent_dir(
        self, companion_tools: FakeSubprocess
    ) -> None:
        write_manifest("pi", [])

        uninstall(None)

        (call,) = [
            kwargs
            for argv, kwargs in companion_tools.calls
            if argv == ["fai-hooks", "uninstall", "pi"]
        ]
        assert call["env"]["PI_CODING_AGENT_DIR"] == str(_pi_agent_dir())

    def test_retries_a_memory_teardown_skipped_for_missing_flags(
        self, companion_tools: FakeSubprocess
    ) -> None:
        companion_tools.on(
            "fai-memory",
            "teardown",
            "--help",
            stdout=["--kiro-agent-config --agents --keep-services", _TEARDOWN_HELP],
        )
        _install_memory(True, "claude-code")

        with patch("llm_prompts.install.log") as mock_log:
            uninstall(None)
        uninstall(None)

        mock_log.assert_any_call(
            "warn",
            "fai-memory teardown lacks --agent, --keep-service, skipped it. Update"
            " fai-memory, then run `fai-memory teardown --agent claude-code"
            " --keep-service`.",
        )
        assert _teardown_calls(companion_tools) == [
            "fai-hooks uninstall claude-code",
            "fai-memory teardown --agent claude-code --keep-service",
        ]

    def test_reports_a_failing_teardown(self, companion_tools: FakeSubprocess) -> None:
        companion_tools.on("fai-hooks", "uninstall", "claude-code", returncode=3)
        companion_tools.on("fai-hooks", "uninstall", "claude-code", "--help")
        write_manifest("claude-code", [])

        with patch("llm_prompts.install.log") as mock_log:
            uninstall(None)

        mock_log.assert_any_call(
            "error", "`fai-hooks uninstall claude-code` failed with exit code 3."
        )

    def test_skips_tools_without_a_teardown_command(
        self, companion_tools: FakeSubprocess
    ) -> None:
        companion_tools.on("fai-hooks", returncode=2)
        companion_tools.on("fai-memory", "teardown", "--help", returncode=2)
        _install_memory(False, "claude-code")

        with patch("llm_prompts.install.log") as mock_log:
            uninstall(None)

        assert _teardown_calls(companion_tools) == []
        mock_log.assert_any_call(
            "warn",
            "fai-memory has no `teardown` command, skipped it. Update fai-memory,"
            " then run `fai-memory teardown --agent claude-code`.",
        )

    def test_skips_missing_tools(
        self, fake_subprocess: FakeSubprocess, real_teardown: None
    ) -> None:
        write_manifest("claude-code", [])

        with patch("llm_prompts.install.user_binary", return_value=None):
            uninstall(None)

        assert fake_subprocess.commands == []

    def test_runs_nothing_when_nothing_was_installed(
        self, companion_tools: FakeSubprocess
    ) -> None:
        uninstall(None)

        assert _teardown_calls(companion_tools) == []


class TestClaudeStatusline:
    def _source(self, tmp_path: Path) -> Path:
        source = tmp_path / "statusline.js"
        source.write_text("// status line", encoding="utf-8")
        return source

    def _home(self, tmp_path: Path) -> Path:
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        return home

    def test_sets_status_line_when_absent(self, tmp_path: Path) -> None:
        home = self._home(tmp_path)
        settings_path = home / ".claude" / "settings.json"
        settings_path.write_text(json.dumps({"model": "x"}), encoding="utf-8")
        with patch("llm_prompts.install.Path.home", return_value=home):
            install_claude_statusline(self._source(tmp_path))
            data = json.loads(settings_path.read_text(encoding="utf-8"))
            assert data["model"] == "x"
            assert data["statusLine"]["type"] == "command"
            script = home / ".claude" / "llm-prompts-statusline.js"
            assert script.is_file()
            assert str(script) in data["statusLine"]["command"]

    def test_keeps_existing_status_line(self, tmp_path: Path) -> None:
        home = self._home(tmp_path)
        settings_path = home / ".claude" / "settings.json"
        mine = {"statusLine": {"type": "command", "command": "mine"}}
        settings_path.write_text(json.dumps(mine), encoding="utf-8")
        with patch("llm_prompts.install.Path.home", return_value=home):
            install_claude_statusline(self._source(tmp_path))
        assert json.loads(settings_path.read_text(encoding="utf-8")) == mine

    def test_reinstall_refreshes_own_script(self, tmp_path: Path) -> None:
        home = self._home(tmp_path)
        source = self._source(tmp_path)
        with patch("llm_prompts.install.Path.home", return_value=home):
            install_claude_statusline(source)
            source.write_text("// new status line", encoding="utf-8")
            install_claude_statusline(source)
        script = home / ".claude" / "llm-prompts-statusline.js"
        assert script.read_text(encoding="utf-8") == "// new status line"

    def test_uninstall_removes_only_its_own_status_line(self, tmp_path: Path) -> None:
        home = self._home(tmp_path)
        settings_path = home / ".claude" / "settings.json"
        with patch("llm_prompts.install.Path.home", return_value=home):
            settings_path.write_text("{}", encoding="utf-8")
            install_claude_statusline(self._source(tmp_path))
            remove_claude_statusline()
            assert json.loads(settings_path.read_text(encoding="utf-8")) == {}
            assert not (home / ".claude" / "llm-prompts-statusline.js").exists()
            mine = {"statusLine": {"type": "command", "command": "mine"}}
            settings_path.write_text(json.dumps(mine), encoding="utf-8")
            remove_claude_statusline()
        assert json.loads(settings_path.read_text(encoding="utf-8")) == mine
