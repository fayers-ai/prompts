"""Tests for the llm-prompts folders and the listing of leftover old files."""

from __future__ import annotations

import shlex
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from conftest import run_capturing_exit

from llm_prompts import cli, tool_paths
from llm_prompts import home as home_module
from llm_prompts.home import Home

pytestmark = pytest.mark.platform_specific


def _tool(base: Path, kind: str) -> Path:
    return base / "llm-prompts" / kind


def _xdg(kind: str) -> Path:
    return tool_paths.tool_dir("llm-prompts", kind)


def test_folders_sit_under_the_shared_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(tool_paths.ROOT_ENV, str(tmp_path))
    home = Home()

    assert home.tool_dir("config") == _tool(tmp_path, "config")
    assert home.live_dir("cache") == _tool(tmp_path, "cache")


def test_an_install_root_holds_its_own_shared_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(tool_paths.ROOT_ENV, str(tmp_path / "live"))
    home = Home()
    home.root = tmp_path / "install"

    assert home.tool_dir("data") == tmp_path / "install" / ".local/share/llm-prompts"
    assert home.tool_dir("config") == tmp_path / "install" / ".config/llm-prompts"
    assert home.live_dir("state") == _tool(tmp_path / "live", "state")


def test_old_files_are_neither_read_nor_copied(isolated_home: Path) -> None:
    old_config = isolated_home / ".config" / "llm-prompts"
    old_shared = tool_paths.root() / "llm-prompts"
    _write(old_config / "receipts.json", old_shared / "config" / "config.toml")
    home = Home()

    assert home.tool_dir("data") == _xdg("data")
    assert home.config_dir() == _xdg("config")
    assert not (home.tool_dir("data") / "receipts.json").exists()
    assert not (home.config_dir() / "config.toml").exists()


def _write(*paths: Path) -> None:
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")


def test_leftovers_lists_old_folders_and_pre_root_files(isolated_home: Path) -> None:
    root = tool_paths.root()
    old_config = isolated_home / ".config" / "llm-prompts"
    _write(
        root / "cline-hooks" / "state" / "s.json",
        root / "mcp-memory" / "state" / "s.json",
        root / "llm-prompts" / "config" / "config.toml",
        root / "auto-update.lock",
        root / "receipts.json",
        old_config / "config.toml",
        old_config / "telemetry.json",
        old_config / "contribute-worktrees.json.bak-x",
    )
    (root / "llm-prompts" / "cache").mkdir(parents=True)

    assert home_module.leftovers() == [
        root / "cline-hooks" / "state",
        root / "llm-prompts" / "config",
        root / "mcp-memory" / "state",
        root / "auto-update.lock",
        old_config / "contribute-worktrees.json.bak-x",
        old_config / "telemetry.json",
    ]
    assert (root / "cline-hooks" / "state" / "s.json").exists()


def test_leftovers_skips_live_folders_under_a_root_override(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(tool_paths.ROOT_ENV, str(tmp_path))
    _write(
        tmp_path / "cline-hooks" / "state" / "s.json",
        isolated_home / ".config" / "llm-prompts" / "telemetry.json",
    )

    assert home_module.leftovers() == []


def test_leftovers_skips_live_files_when_config_and_data_share_a_folder(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(isolated_home / "same"))
    monkeypatch.setenv("XDG_DATA_HOME", str(isolated_home / "same"))
    _write(isolated_home / "same" / "llm-prompts" / "receipts.json")

    assert home_module.leftovers() == []


def test_leftovers_skips_the_folder_of_the_service_database(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tool_paths.root() / "mcp-memory" / "data" / "memory.db"
    _write(database)
    monkeypatch.setattr(
        "llm_prompts.benchmark.cell.audit.live_memory", lambda: (database, 1)
    )

    assert home_module.leftovers() == []


def test_leftovers_skips_a_folder_with_a_file_it_cannot_read(
    isolated_home: Path,
) -> None:
    unreadable = tool_paths.root() / "mcp-memory" / "data" / "work.sqlite3"
    _write(unreadable)
    unreadable.chmod(0)

    assert home_module.leftovers() == []


@pytest.mark.parametrize("command", [["settings", "--check"], ["doctor"]])
def test_settings_check_prints_leftovers_and_deletes_none(
    isolated_home: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    command: list[str],
) -> None:
    leftover = tool_paths.root() / "mcp-memory" / "state" / "s.json"
    _write(leftover)

    monkeypatch.setattr("sys.argv", ["llm-prompts", *command])
    run_capturing_exit(cli.main)

    out = capsys.readouterr().out
    assert home_module.tilde(leftover.parent) in out
    assert leftover.exists()


@pytest.mark.parametrize(
    "names", [["memory.db"], ["my work.sqlite3"], ["data/memory.db", "state/old"]]
)
def test_settings_check_names_each_old_memory_database_as_one_to_move(
    isolated_home: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    names: list[str],
) -> None:
    old = tool_paths.root() / "mcp-memory"
    databases = [old / ("" if "/" in name else "data/") / name for name in names]
    other, unreadable = old / "data" / "cache.sqlite", old / "data" / "locked"
    for database in [*databases, other]:
        database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database)) as db:
            db.execute(f"create table {'x' if database == other else 'entities'} (n)")
    _write(unreadable)
    unreadable.chmod(0)

    monkeypatch.setattr("sys.argv", ["llm-prompts", "settings", "--check"])
    run_capturing_exit(cli.main)

    out = capsys.readouterr().out
    assert "you can delete" not in out
    assert other.name not in out
    for database in databases:
        assert f"--source {shlex.quote(home_module.tilde(database))}" in out
    assert ("keep the others" in out) == (len(databases) > 1)


def test_settings_check_does_not_name_an_old_backup_as_a_database_to_move(
    isolated_home: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = tool_paths.root() / "mcp-memory"
    stamp = "20261206T010203000000Z"
    backups = [
        old / f"data/backups/memory-{stamp}.db",
        old / f"data/backups/memory-{stamp}.db.partial",
        old / f"mine/memory-{stamp}.db",
    ]
    legacy = old / "data" / "backups" / "memory.db"
    for database in [*backups, legacy]:
        database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database)) as db:
            db.execute("create table entities (n)")

    monkeypatch.setattr("sys.argv", ["llm-prompts", "settings", "--check"])
    run_capturing_exit(cli.main)

    out = capsys.readouterr().out
    assert f"--source {shlex.quote(home_module.tilde(legacy))}" in out
    assert stamp not in out
    assert "you can delete" not in out


def test_settings_check_says_when_nothing_is_left(
    isolated_home: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.argv", ["llm-prompts", "settings", "--check"])
    run_capturing_exit(cli.main)

    assert "No leftover" in capsys.readouterr().out
