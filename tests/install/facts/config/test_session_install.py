"""Claude Code's settings file and the uninstall branches come from core facts."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts import claude_models
from llm_prompts.config.claude.env import try_set_claude_code_env
from llm_prompts.install import (
    AGENT_CLASSES,
    _disallow_update_claude_code,
    _enabled_claude_plugin_paths,
    _frontend_home,
    _pi_rules_dir,
    main as install_main,
    try_allow_update_claude_code,
    uninstall,
)
from llm_prompts.render.template import env_set

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

_RULE = "Bash(fai-prompts update *)"


@pytest.fixture
def claude_dir(isolated_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Claude Code's base folder, with core's settings file set to `other.json`."""
    monkeypatch.setattr(ClaudeCode, "settings_file", "other.json")
    folder = isolated_home / ClaudeCode.base_path
    folder.mkdir(parents=True)
    return folder


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _read(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def test_allowing_update_writes_the_core_settings_file(claude_dir: Path) -> None:
    _write(claude_dir / "other.json", {})
    _write(claude_dir / "settings.json", {})
    try_allow_update_claude_code()
    assert _read(claude_dir / "other.json")["permissions"]["allow"] == [_RULE]
    assert _read(claude_dir / "settings.json") == {}


def test_allowing_update_creates_no_settings_file_where_none_exists(
    isolated_home: Path,
) -> None:
    try_allow_update_claude_code()
    base = isolated_home / ClaudeCode.base_path
    assert not (base / ClaudeCode.settings_file).exists()


def test_disallowing_update_edits_the_core_settings_file(claude_dir: Path) -> None:
    _write(claude_dir / "other.json", {"permissions": {"allow": [_RULE]}})
    _disallow_update_claude_code()
    assert _RULE not in _read(claude_dir / "other.json")["permissions"]["allow"]


def test_env_set_reads_the_env_block_of_the_core_settings_file(
    claude_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FLAG", raising=False)
    _write(claude_dir / "other.json", {"env": {"FLAG": "1"}})
    assert env_set("FLAG")


def test_model_catalogue_reads_the_core_settings_file(
    claude_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_USE_BEDROCK", raising=False)
    _write(claude_dir / "other.json", {"availableModels": ["m"]})
    assert claude_models.catalogue() == {"m": "m"}


def test_claude_env_is_written_to_the_core_settings_file(claude_dir: Path) -> None:
    _write(claude_dir / "other.json", {})
    _write(claude_dir / "settings.json", {})
    try_set_claude_code_env()
    env = _read(claude_dir / "other.json")["env"]
    assert env["CLAUDE_CODE_ENABLE_TODO_TOOLS"] == "1"
    assert _read(claude_dir / "settings.json") == {}


def test_enabled_plugins_are_read_from_the_core_settings_file(
    claude_dir: Path, tmp_path: Path
) -> None:
    install_path = tmp_path / "plugin-install"
    install_path.mkdir()
    _write(claude_dir / "other.json", {"enabledPlugins": {"tool@market": True}})
    _write(
        claude_dir / "plugins" / "installed_plugins.json",
        {"plugins": {"tool@market": [{"installPath": str(install_path)}]}},
    )
    assert _enabled_claude_plugin_paths() == {"tool": install_path}


def _install_copy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    copy: type[Frontend],
    like: type[Frontend],
) -> Path:
    """Install `copy` into a fake home and return that home."""
    home = tmp_path / "home"
    home.mkdir()
    if copy.base_dir_env:
        monkeypatch.delenv(copy.base_dir_env, raising=False)
    monkeypatch.setitem(AGENT_CLASSES, copy.name, AGENT_CLASSES[like.name])
    manifest = tmp_path / "installed.json"
    monkeypatch.setattr("llm_prompts.install.Path.home", lambda: home)
    monkeypatch.setattr("llm_prompts.install.shutil.which", lambda *_a, **_kw: None)
    monkeypatch.setattr("llm_prompts.install._discover_overlay_paths", lambda **_kw: [])
    monkeypatch.setattr("llm_prompts.render.manifest.manifest_path", lambda: manifest)
    install_main([copy.name])
    return home


@pytest.mark.usefixtures("core_tree")
def test_uninstalling_a_claude_code_copy_removes_the_update_permission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    home = _install_copy(tmp_path, monkeypatch, copy, ClaudeCode)
    assert copy.settings_file
    settings = home / copy.base_path / copy.settings_file
    _write(settings, {"permissions": {"allow": [_RULE]}})
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
    ):
        uninstall([copy.name])
    assert _RULE not in _read(settings).get("permissions", {}).get("allow", [])


@pytest.mark.usefixtures("core_tree")
def test_uninstalling_a_pi_copy_removes_its_empty_rules_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    home = _install_copy(tmp_path, monkeypatch, copy, Pi)
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
    ):
        assert _frontend_home(copy) == _frontend_home(Pi)
        rules = _pi_rules_dir()
        rules.mkdir(parents=True, exist_ok=True)
        uninstall([copy.name])
        assert not rules.exists()
