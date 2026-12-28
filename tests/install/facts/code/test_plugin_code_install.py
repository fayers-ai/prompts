"""Extension and plugin code installs go to the folder core names for each kind."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core import InstallKind
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts.frontends import source_dir
from llm_prompts.install import (
    _CLAUDE_MODS_MIN_VERSION,
    AGENT_CLASSES,
    _cli_version,
    main as install_main,
)

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import FakeSubprocess
    from fai_core import CliFacts, Frontend

pytestmark = pytest.mark.usefixtures("bare_tree")

MIN_VERSION = ".".join(map(str, _CLAUDE_MODS_MIN_VERSION))
PLUGIN_NAME = "demo"


def _own_binary(cls: type[ClaudeCode]) -> CliFacts:
    return ClaudeCode.cli().__class__(
        binary=cls.name, headless_flags=ClaudeCode.cli().headless_flags
    )


def _extension(tmp_path: Path, copy: type[Frontend], label: str, text: str) -> Path:
    """Build an overlay root `label` with `demo.ts` in the extensions of `copy`."""
    overlay = tmp_path / label
    extensions = source_dir(overlay, copy) / "extensions"
    extensions.mkdir(parents=True)
    (extensions / "demo.ts").write_text(text, encoding="utf-8")
    return overlay


def _plugin(tmp_path: Path, copy: type[Frontend], switch: str | None) -> Path:
    """Build an overlay root whose mods folder for `copy` holds the plugin `demo`."""
    overlay = tmp_path / "plugin-overlay"
    root = source_dir(overlay, copy)
    manifest = root / "mods" / PLUGIN_NAME / ".claude-plugin" / "plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"name": PLUGIN_NAME}), encoding="utf-8")
    if switch is not None:
        (root / "plugin.json").write_text(
            json.dumps({"switch": switch}), encoding="utf-8"
        )
    return overlay


def _register(
    monkeypatch: pytest.MonkeyPatch,
    copy: type[Frontend],
    like: type[Frontend],
) -> None:
    """Give `copy` the agent class of `like` and no base dir env."""
    if copy.base_dir_env:
        monkeypatch.delenv(copy.base_dir_env, raising=False)
    monkeypatch.setitem(AGENT_CLASSES, copy.name, AGENT_CLASSES[like.name])


def _install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    copy: type[Frontend],
    overlays: list[Path],
    version: str | None = None,
) -> Path:
    """Run a full install for `copy` and return the fake home.

    The copy's own CLI binary exists only where `version` is given.
    """
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch(
            "llm_prompts.install.shutil.which",
            side_effect=lambda name, **_kw: (
                f"/bin/{name}" if version is not None and name == copy.name else None
            ),
        ),
        patch("llm_prompts.install._discover_overlay_paths", return_value=overlays),
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
    ):
        install_main([copy.name])
    return home


def _found(home: Path, filename: str) -> list[Path]:
    return sorted(home.rglob(filename))


@pytest.mark.usefixtures("core_tree")
def test_extension_lands_in_the_folder_the_copys_extensions_kind_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _register(monkeypatch, copy, Pi)
    overlay = _extension(tmp_path, copy, "overlay", "export default 1;\n")
    home = _install(tmp_path, monkeypatch, copy, [overlay])
    (installed,) = _found(home, "demo.ts")
    assert installed.parent.name == copy.install_subdirs[InstallKind.EXTENSIONS]
    assert installed.read_text(encoding="utf-8") == "export default 1;\n"


@pytest.mark.usefixtures("core_tree")
def test_frontend_with_no_extension_or_plugin_kind_gets_no_code_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)
    _register(monkeypatch, copy, Codex)
    assert InstallKind.EXTENSIONS not in copy.install_subdirs
    assert InstallKind.PLUGINS not in copy.install_subdirs
    extension = _extension(tmp_path, copy, "extension-overlay", "export default 1;\n")
    plugin = _plugin(tmp_path, copy, "mods.enabled")
    home = _install(tmp_path, monkeypatch, copy, [extension, plugin])
    assert not _found(home, "demo.ts")
    assert not _found(home, "plugin.json")


@pytest.mark.usefixtures("core_tree")
def test_later_overlay_extension_replaces_the_earlier_one_of_the_same_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _register(monkeypatch, copy, Pi)
    first = _extension(tmp_path, copy, "first", "export default 'first';\n")
    second = _extension(tmp_path, copy, "second", "export default 'second';\n")
    home = _install(tmp_path, monkeypatch, copy, [first, second])
    (installed,) = _found(home, "demo.ts")
    assert installed.read_text(encoding="utf-8") == "export default 'second';\n"


@pytest.mark.usefixtures("core_tree")
def test_unmanaged_extension_file_is_kept_and_named_in_a_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _register(monkeypatch, copy, Pi)
    overlay = _extension(tmp_path, copy, "overlay", "export default 'ours';\n")
    home = _install(tmp_path, monkeypatch, copy, [overlay])
    (installed,) = _found(home, "demo.ts")
    installed.write_text("export default 'theirs';\n", encoding="utf-8")
    (tmp_path / "installed.json").unlink()
    capsys.readouterr()
    _install(tmp_path, monkeypatch, copy, [overlay])
    assert installed.read_text(encoding="utf-8") == "export default 'theirs';\n"
    assert "demo.ts" in capsys.readouterr().err


@pytest.mark.usefixtures("core_tree")
def test_extension_with_no_source_left_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _register(monkeypatch, copy, Pi)
    overlay = _extension(tmp_path, copy, "overlay", "export default 1;\n")
    home = _install(tmp_path, monkeypatch, copy, [overlay])
    (installed,) = _found(home, "demo.ts")
    (source_dir(overlay, copy) / "extensions" / "demo.ts").unlink()
    _install(tmp_path, monkeypatch, copy, [overlay])
    assert not installed.exists()


@pytest.fixture
def acme(monkeypatch: pytest.MonkeyPatch) -> type[ClaudeCode]:
    """A copy of Claude Code whose CLI binary is its own name."""
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    monkeypatch.setattr(copy, "cli", classmethod(_own_binary))
    monkeypatch.setattr("llm_prompts.install._cli_version", _cli_version)
    _register(monkeypatch, copy, ClaudeCode)
    return copy  # type: ignore[return-value]


def _prints(
    fake_subprocess: FakeSubprocess, copy: type[Frontend], version: str
) -> None:
    fake_subprocess.on_match(
        lambda argv: argv[1:] == ["--version"] and argv[0].endswith(copy.name),
        stdout=f"{version} (Acme)\n",
    )


def test_plugin_lands_in_the_folder_the_copys_plugins_kind_names(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_subprocess: FakeSubprocess,
    acme: type[ClaudeCode],
) -> None:
    _prints(fake_subprocess, acme, MIN_VERSION)
    overlay = _plugin(tmp_path, acme, "mods.enabled")
    home = _install(tmp_path, monkeypatch, acme, [overlay], MIN_VERSION)
    (manifest,) = _found(home, "plugin.json")
    plugin = manifest.parent.parent
    assert plugin.name == PLUGIN_NAME
    assert plugin.parent.name == acme.install_subdirs[InstallKind.PLUGINS]


def test_plugin_is_not_copied_while_its_switch_setting_is_off(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_subprocess: FakeSubprocess,
    isolated_config_dir: Path,
    acme: type[ClaudeCode],
) -> None:
    (isolated_config_dir / "config.toml").write_text("[mods]\nenabled = false\n")
    _prints(fake_subprocess, acme, MIN_VERSION)
    overlay = _plugin(tmp_path, acme, "mods.enabled")
    home = _install(tmp_path, monkeypatch, acme, [overlay], MIN_VERSION)
    assert not _found(home, "plugin.json")


def test_plugin_is_not_copied_when_the_copys_cli_is_older_than_the_minimum(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_subprocess: FakeSubprocess,
    capsys: pytest.CaptureFixture[str],
    acme: type[ClaudeCode],
) -> None:
    _prints(fake_subprocess, acme, "0.0.1")
    overlay = _plugin(tmp_path, acme, "mods.enabled")
    home = _install(tmp_path, monkeypatch, acme, [overlay], "0.0.1")
    assert not _found(home, "plugin.json")
    assert MIN_VERSION in capsys.readouterr().err
