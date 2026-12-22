"""Seed settings, packages, statusline and permissions install by install kind."""

from __future__ import annotations

from dataclasses import dataclass
import json
import shutil
import subprocess
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from fai_core import InstallKind
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
from support.frontends import new_frontend

from llm_prompts import frontends
from llm_prompts.install import (
    AGENT_CLASSES,
    main as install_main,
)
from llm_prompts.install.claude_statusline import install_claude_statusline
from llm_prompts.install.pi.permissions import _claude_mcp_permissions

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from fai_core import Frontend
    import pytest

STATUSLINE_NAME = "llm-prompts-statusline.js"
PACKAGE = "npm:demo@1.0.0"


class _Cli:
    """Fake command line tool: records the calls made to it and runs hooks on them."""

    def __init__(self, binary: str, base: Path) -> None:
        self.binary = binary
        self.base = base
        self.calls: list[list[str]] = []

    def run(self, cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        if cmd[0].endswith(self.binary):
            self.calls.append(cmd[1:])
            self._write_package(cmd[1:])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def _write_package(self, args: list[str]) -> None:
        if len(args) != 2 or not args[1].startswith("npm:"):
            return
        name = args[1].removeprefix("npm:").rpartition("@")[0]
        folder = self.base / "npm" / "node_modules" / name
        if args[0] == "install":
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "package.json").write_text(
                json.dumps({"name": name, "version": "1.0.0"}), encoding="utf-8"
            )
        elif args[0] == "remove":
            shutil.rmtree(folder, ignore_errors=True)


@dataclass
class _Setup:
    """A frontend copy and the prompts tree an install of it reads."""

    tmp_path: Path
    monkeypatch: pytest.MonkeyPatch
    copy: type[Frontend]
    like: type[Frontend]
    core: Path

    @property
    def home(self) -> Path:
        return self.tmp_path / "home"

    def install(
        self,
        overlays: Sequence[Path] = (),
        *,
        on_path: bool = True,
        trusted: bool = False,
    ) -> _Cli:
        self.home.mkdir(exist_ok=True)
        if self.copy.base_dir_env:
            self.monkeypatch.delenv(self.copy.base_dir_env, raising=False)
        self.monkeypatch.setitem(
            AGENT_CLASSES, self.copy.name, AGENT_CLASSES[self.like.name]
        )
        for module in ("install", "size.guard", "cli"):
            self.monkeypatch.setattr(
                f"llm_prompts.{module}.prompts_dir", lambda _m: self.core
            )
        binary = self.copy.cli().binary
        cli = _Cli(binary, self.home / self.copy.base_path)

        def which(command: str, path: str | None = None) -> str | None:
            del path
            return f"/usr/bin/{command}" if on_path and command == binary else None

        with (
            patch("llm_prompts.install.Path.home", return_value=self.home),
            patch("llm_prompts.install.shutil.which", side_effect=which),
            patch("llm_prompts.install.subprocess.run", side_effect=cli.run),
            patch(
                "llm_prompts.install._running_as_installed_tool", return_value=trusted
            ),
            patch(
                "llm_prompts.install._discover_overlay_paths",
                return_value=list(overlays),
            ),
            patch(
                "llm_prompts.render.manifest.manifest_path",
                return_value=self.tmp_path / "installed.json",
            ),
        ):
            install_main([self.copy.name])
        return cli


def _setup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_prompts: Path,
    like: type[Frontend],
) -> _Setup:
    copy = new_frontend(monkeypatch, like=like)
    core = tmp_path / "core"
    shutil.copytree(synthetic_prompts, core)
    return _Setup(tmp_path, monkeypatch, copy, like, core)


def _put(root: Path, copy: type[Frontend], relative: str, text: str) -> None:
    path = frontends.source_dir(root, copy) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _settings_file(home: Path, copy: type[Frontend]) -> Path:
    assert copy.settings_file is not None
    return home / copy.base_path / copy.settings_file


def _kind_dir(home: Path, copy: type[Frontend], kind: InstallKind) -> Path:
    return home / copy.install_paths[kind]


def _packages_overlay(
    tmp_path: Path, copy: type[Frontend], packages: list[str]
) -> Path:
    overlay = tmp_path / "overlay"
    _put(overlay, copy, "settings.json", json.dumps({"packages": packages}))
    return overlay


def test_seed_file_lands_in_the_folder_the_seed_install_kind_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synthetic_prompts: Path
) -> None:
    setup = _setup(tmp_path, monkeypatch, synthetic_prompts, Pi)
    overlay = tmp_path / "overlay"
    _put(overlay, setup.copy, "seed/demo.json", '{"demo": true}')
    setup.install([overlay])
    seeded = _kind_dir(setup.home, setup.copy, InstallKind.SEED_SETTINGS) / "demo.json"
    assert json.loads(seeded.read_text(encoding="utf-8")) == {"demo": True}


def test_missing_package_is_installed_with_the_frontend_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synthetic_prompts: Path
) -> None:
    setup = _setup(tmp_path, monkeypatch, synthetic_prompts, Pi)
    cli = setup.install([_packages_overlay(tmp_path, setup.copy, [PACKAGE])])
    assert ["install", PACKAGE] in cli.calls


def test_package_install_without_the_cli_on_path_warns_and_does_not_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_prompts: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    setup = _setup(tmp_path, monkeypatch, synthetic_prompts, Pi)
    cli = setup.install(
        [_packages_overlay(tmp_path, setup.copy, [PACKAGE])], on_path=False
    )
    assert cli.calls == []
    assert setup.copy.cli().binary in capsys.readouterr().err


def test_package_no_longer_declared_is_removed_with_the_frontend_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synthetic_prompts: Path
) -> None:
    setup = _setup(tmp_path, monkeypatch, synthetic_prompts, Pi)
    setup.install([_packages_overlay(tmp_path, setup.copy, [PACKAGE])], trusted=True)
    cli = setup.install(
        [_packages_overlay(tmp_path / "later", setup.copy, [])], trusted=True
    )
    assert ["remove", "npm:demo"] in cli.calls


def test_statusline_script_lands_in_the_statusline_folder_and_settings_name_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synthetic_prompts: Path
) -> None:
    setup = _setup(tmp_path, monkeypatch, synthetic_prompts, ClaudeCode)
    _put(setup.core, setup.copy, "statusline.js", "// status\n")
    setup.install()
    script = _kind_dir(setup.home, setup.copy, InstallKind.STATUSLINE) / STATUSLINE_NAME
    assert script.read_text(encoding="utf-8") == "// status\n"
    settings = json.loads(
        _settings_file(setup.home, setup.copy).read_text(encoding="utf-8")
    )
    assert str(script) in settings["statusLine"]["command"]


def test_permissions_step_adds_each_default_rule_the_settings_lack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synthetic_prompts: Path
) -> None:
    setup = _setup(tmp_path, monkeypatch, synthetic_prompts, ClaudeCode)
    overlay = tmp_path / "overlay"
    rules = {
        "allow": ["Bash(demo-a *)"],
        "ask": ["Bash(demo-b *)"],
        "deny": ["Bash(demo-c *)"],
    }
    _put(overlay, setup.copy, "permissions.json", json.dumps(rules))
    settings_file = _settings_file(setup.home, setup.copy)
    settings_file.parent.mkdir(parents=True)
    settings_file.write_text(
        json.dumps({"permissions": {"allow": ["Bash(kept *)"]}}), encoding="utf-8"
    )
    setup.install([overlay])
    permissions = json.loads(settings_file.read_text(encoding="utf-8"))["permissions"]
    assert "Bash(kept *)" in permissions["allow"]
    assert "Bash(demo-a *)" in permissions["allow"]
    assert "Bash(demo-b *)" in permissions["ask"]
    assert "Bash(demo-c *)" in permissions["deny"]


def test_frontend_without_the_four_install_kinds_gets_none_of_their_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synthetic_prompts: Path
) -> None:
    setup = _setup(tmp_path, monkeypatch, synthetic_prompts, Codex)
    _put(setup.core, setup.copy, "statusline.js", "// status\n")
    overlay = _packages_overlay(tmp_path, setup.copy, [PACKAGE])
    _put(overlay, setup.copy, "seed/demo.json", "{}")
    _put(overlay, setup.copy, "permissions.json", '{"allow": ["Bash(demo *)"]}')
    cli = setup.install([overlay])
    written = {p.name for p in setup.home.rglob("*") if p.is_file()}
    assert cli.calls == []
    assert not written & {"demo.json", STATUSLINE_NAME, "settings.json"}


def test_pi_mcp_permissions_read_the_claude_folder_core_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    (home / ClaudeCode.base_path).mkdir(parents=True)
    (home / ClaudeCode.base_path / "settings.json").write_text(
        json.dumps({"permissions": {"allow": []}}), encoding="utf-8"
    )
    moved = tmp_path / "moved"
    moved.mkdir()
    (moved / "settings.json").write_text(
        json.dumps({"permissions": {"allow": ["mcp__demo__*"]}}), encoding="utf-8"
    )
    assert ClaudeCode.base_dir_env is not None
    monkeypatch.setenv(ClaudeCode.base_dir_env, str(moved))
    assert _claude_mcp_permissions(home, lambda: ["demo"]) == {"demo": "allow"}


def test_statusline_goes_to_the_folder_the_base_dir_env_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    moved = tmp_path / "moved"
    assert ClaudeCode.base_dir_env is not None
    monkeypatch.setenv(ClaudeCode.base_dir_env, str(moved))
    monkeypatch.setattr(
        "llm_prompts.install.claude_statusline.user_home", lambda: tmp_path / "home"
    )
    source = tmp_path / "statusline.js"
    source.write_text("// status\n", encoding="utf-8")
    install_claude_statusline(source)
    assert (moved / STATUSLINE_NAME).is_file()
    assert "statusLine" in json.loads((moved / "settings.json").read_text("utf-8"))
    assert not (tmp_path / "home" / ClaudeCode.base_path).exists()
