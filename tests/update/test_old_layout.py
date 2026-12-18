"""Tests for moving the old shared root's files to each tool's current folders."""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from conftest import run_capturing_exit
import pytest
import test_cli
from test_home import _write, _xdg

from llm_prompts import (
    cli,
    home as home_module,
    tool_paths,
)
from llm_prompts.commands.constants import _UPDATE_RESUME_ENV
from llm_prompts.tools.services import services

if TYPE_CHECKING:
    from conftest import FakeSubprocess

pytestmark = pytest.mark.platform_specific


def test_moving_the_old_layout_keeps_a_file_already_in_the_new_folder(
    isolated_home: Path,
) -> None:
    old = tool_paths.root() / "llm-prompts" / "config" / "config.toml"
    new = _xdg("config") / "config.toml"
    _write(old, new)
    new.write_text("new", encoding="utf-8")

    home_module.move_old_layout()

    assert new.read_text(encoding="utf-8") == "new"
    assert old.exists()


def test_update_reads_the_agents_of_an_old_layout(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tool_paths.root()
    old = root / "llm-prompts" / "config" / "installed.json"
    _write(
        old,
        root / "cline-hooks" / "state" / "s" / "s.json",
        root / "mcp-memory" / "data" / "memory.db",
    )
    old.write_text('{"agents": {"kiro": {"files": []}}}', encoding="utf-8")
    install = MagicMock(return_value=False)
    monkeypatch.setattr("llm_prompts.home.config_dir", lambda: _xdg("config"))
    monkeypatch.setattr("llm_prompts.install.main", install)
    monkeypatch.setattr("llm_prompts.install.partial_source", lambda _: "rules")
    monkeypatch.setattr("sys.argv", ["llm-prompts", "update", "--only", "x.md"])

    with pytest.raises(SystemExit):
        cli.main()

    assert install.call_args.args == (["kiro"],)
    assert not old.exists()
    assert (tool_paths.tool_dir("cline-hooks", "state") / "s" / "s.json").exists()
    assert (root / "mcp-memory" / "data" / "memory.db").exists()


def test_update_only_exits_partial_when_old_files_failed_to_move(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tool_paths.root() / "cline-hooks" / "state" / "s.json")
    manifest = _xdg("config") / "installed.json"
    _write(manifest)
    manifest.write_text('{"agents": {"kiro": {"files": []}}}', encoding="utf-8")
    monkeypatch.setattr("llm_prompts.home.config_dir", lambda: _xdg("config"))
    monkeypatch.setattr(
        "llm_prompts.home._move", MagicMock(side_effect=OSError("denied"))
    )
    monkeypatch.setattr("llm_prompts.install.main", MagicMock(return_value=False))
    monkeypatch.setattr("llm_prompts.install.partial_source", lambda _: "rules")
    monkeypatch.setattr("sys.argv", ["llm-prompts", "update", "--only", "x.md"])

    with pytest.raises(SystemExit) as exited:
        cli.main()

    assert exited.value.code == cli.PARTIAL_UPDATE_EXIT


def test_update_exits_partial_when_old_files_failed_to_move(
    capsys: pytest.CaptureFixture[str],
) -> None:
    held = {"cline-hooks": ["old_layout_move_failed"] * 2}
    with patch("llm_prompts.cli.move_old_layout", return_value=held):
        exit_code, _ = test_cli.TestUpdateSizeGuardSkipExitCode()._run_update(
            False, set()
        )
    assert exit_code == cli.PARTIAL_UPDATE_EXIT
    assert (
        "cline-hooks (could not move its files out of the old shared root)"
        in capsys.readouterr().out
    )


def test_the_old_memory_database_is_moved_by_migrate_db(
    isolated_home: Path,
    fake_subprocess: FakeSubprocess,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = tool_paths.root() / "mcp-memory" / "data" / "memory.db"
    _write(database)
    default = tool_paths.tool_dir("mcp-memory", "data") / "memory.db"
    monkeypatch.setattr(
        "llm_prompts.benchmark.cell.audit.live_memory", lambda: (default, 1)
    )

    with patch("shutil.which", return_value="/bin/fai-memory"):
        assert cli._auto_migrate_memory_db(home_module.old_memory_source()) == {}

    assert fake_subprocess.commands == [
        ["/bin/fai-memory", "utils", "migrate-db", "--source", str(database)]
    ]


def _sqlite(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"SQLite format 3\x00rest")
    return path


def test_moving_the_old_layout_leaves_every_sqlite_database(
    isolated_home: Path,
) -> None:
    old = tool_paths.root() / "mcp-memory" / "data"
    custom = _sqlite(old / "custom.sqlite")
    nested = _sqlite(old / "backups" / "copy.db")
    _write(old / "custom.sqlite-wal", old / "notes.txt")

    home_module.move_old_layout()

    assert custom.exists()
    assert nested.exists()
    assert (old / "custom.sqlite-wal").exists()
    assert (tool_paths.tool_dir("mcp-memory", "data") / "notes.txt").exists()


def test_a_failed_copy_across_filesystems_leaves_no_partial_file(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = tool_paths.root() / "llm-prompts" / "config" / "config.toml"
    _write(old)
    rename = os.rename

    def cross_device(source: Path, target: Path) -> None:
        if Path(source) == old:
            raise OSError(errno.EXDEV, "cross-device link")
        rename(source, target)

    def fail_copy(_source: Path, target: Path, **_kwargs: object) -> None:
        Path(target).write_text("part", encoding="utf-8")
        raise OSError(errno.ENOSPC, "no space")

    monkeypatch.setattr("os.rename", cross_device)
    monkeypatch.setattr("shutil.copy2", fail_copy)
    other = _xdg("config") / ".config.toml.moving"
    _write(other)

    assert home_module.move_old_layout() == {
        "llm-prompts": ["old_layout_move_failed", "old_layout_move_failed"]
    }

    assert old.exists()
    assert list(_xdg("config").iterdir()) == [other]


def test_a_copy_across_filesystems_moves_the_file(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = tool_paths.root() / "llm-prompts" / "config" / "config.toml"
    _write(old)
    rename = os.rename

    def cross_device(source: Path, target: Path) -> None:
        if Path(source) == old:
            raise OSError(errno.EXDEV, "cross-device link")
        rename(source, target)

    monkeypatch.setattr("os.rename", cross_device)

    home_module.move_old_layout()

    assert not old.exists()
    assert [path.name for path in _xdg("config").iterdir()] == ["config.toml"]


def test_an_install_root_moves_nothing(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = tool_paths.root() / "llm-prompts" / "config" / "config.toml"
    _write(old)
    monkeypatch.setattr(home_module._HOME, "root", isolated_home / "install")

    home_module.move_old_layout()

    assert old.exists()


def test_a_shared_root_has_no_old_memory_database_to_move(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(tool_paths.ROOT_ENV, str(isolated_home / "shared"))
    _write(home_module.old_memory_database())

    assert home_module.old_memory_source() == []


def test_the_old_memory_database_stays_when_the_default_one_exists(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    default = tool_paths.tool_dir("mcp-memory", "data") / "memory.db"
    _write(home_module.old_memory_database(), default)
    monkeypatch.setattr(
        "llm_prompts.benchmark.cell.audit.live_memory", lambda: (default, 1)
    )

    assert home_module.old_memory_source() == []


def test_the_old_memory_database_the_service_reads_is_moved(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = home_module.old_memory_database()
    _write(old)
    monkeypatch.setattr(
        "llm_prompts.benchmark.cell.audit.live_memory", lambda: (old, 1)
    )

    assert home_module.old_memory_source() == ["--source", str(old)]


def _update_memory(monkeypatch: pytest.MonkeyPatch) -> int | str | None:
    """Run update with mcp-memory changed, stubbing all but its DB move and restart."""
    for target, value in {
        "sys.argv": ["llm-prompts", "update"],
        "llm_prompts.render.manifest.read_manifest": lambda: {"kiro": {"files": []}},
        "llm_prompts.cli._pull_local_sources": lambda *_: {"mcp-memory"},
        "llm_prompts.tools.setup.detect_stale_local_tools": set,
        "llm_prompts.tools.setup.run_setup": lambda **_: False,
        "llm_prompts.install.main": lambda *_, **__: False,
        "llm_prompts.cli._get_installed_dist": lambda _: None,
        "llm_prompts.tools.plugins.pull_plugin_sources": lambda _: {},
        "llm_prompts.cli._reconfigure_agents": lambda *_, **__: None,
        "llm_prompts.cli._flush_memory_telemetry": lambda: None,
        "shutil.which": lambda name, **_: f"/bin/{name}",
    }.items():
        monkeypatch.setattr(target, value)
    return run_capturing_exit(cli.main)


def test_update_leaves_a_service_that_reads_another_homes_database(
    isolated_home: Path,
    fake_subprocess: FakeSubprocess,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    foreign = tmp_path / "other-home" / "memory.db"
    _write(foreign, services().memory_unit)
    home_module.old_memory_database().parent.mkdir(parents=True)
    home_module.old_memory_database().symlink_to(foreign)
    monkeypatch.setattr(
        "llm_prompts.benchmark.cell.audit.live_memory", lambda: (foreign, 1)
    )

    assert _update_memory(monkeypatch) is None

    assert not [c for c in fake_subprocess.commands if c[0] == "/bin/fai-memory"]
    assert str(foreign) in capsys.readouterr().err


@pytest.mark.parametrize(
    ("override", "setting"),
    [
        ("", "EnvironmentFile=/etc/mcp-memory.env"),
        ("", "  EnvironmentFile = /etc/mcp-memory.env"),
        (".d/override.conf", "EnvironmentFile=/etc/mcp-memory.env"),
    ],
)
def test_update_leaves_a_service_that_sets_its_environment_elsewhere(
    isolated_home: Path,
    fake_subprocess: FakeSubprocess,
    monkeypatch: pytest.MonkeyPatch,
    override: str,
    setting: str,
) -> None:
    unit = services().memory_unit
    _write(unit, Path(f"{unit}{override}"))
    Path(f"{unit}{override}").write_text(f"[Service]\n{setting}\n", encoding="utf-8")

    assert _update_memory(monkeypatch) is None

    assert not [c for c in fake_subprocess.commands if c[0] == "/bin/fai-memory"]


def test_update_exits_partial_when_the_memory_database_move_fails(
    isolated_home: Path,
    fake_subprocess: FakeSubprocess,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_subprocess.on("/bin/fai-memory", "utils", "migrate-db", returncode=1)

    assert _update_memory(monkeypatch) == cli.PARTIAL_UPDATE_EXIT


@pytest.mark.parametrize("returncode", [1, cli._ARGPARSE_USAGE_ERROR])
def test_a_failed_move_of_the_old_memory_database_is_reported(
    isolated_home: Path, fake_subprocess: FakeSubprocess, returncode: int
) -> None:
    fake_subprocess.on("/bin/fai-memory", "utils", "migrate-db", returncode=returncode)

    with patch("shutil.which", return_value="/bin/fai-memory"):
        assert cli._auto_migrate_memory_db(["--source", "old.db"]) == {
            "mcp-memory": ["memory_move_failed", "memory_move_failed"]
        }

    assert fake_subprocess.commands == [
        ["/bin/fai-memory", "utils", "migrate-db", "--source", "old.db"]
    ]


def test_moving_the_old_layout_does_not_scan_a_folder_whose_target_exists(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = tool_paths.root() / "llm-prompts" / "state" / "benchmark" / "run" / "a.json"
    new = tool_paths.tool_dir("llm-prompts", "state") / "benchmark"
    _write(old)
    new.mkdir(parents=True)
    scan = MagicMock(return_value=set())
    monkeypatch.setattr("llm_prompts.home._databases", scan)

    home_module.move_old_layout()

    scan.assert_not_called()


def test_a_resumed_update_does_not_scan_the_old_layout_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        _UPDATE_RESUME_ENV,
        json.dumps({"changed_sources": [], "size_baseline": {}}),
    )
    with patch("llm_prompts.cli.move_old_layout", return_value={}) as move:
        test_cli.TestUpdateSizeGuardSkipExitCode()._run_update(False, set())
    move.assert_not_called()
