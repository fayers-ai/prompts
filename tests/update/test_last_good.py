"""Tests for the copy of a uv tool env saved before it updates."""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.tools import auto_update, setup
from llm_prompts.tools.env import last_good

if TYPE_CHECKING:
    from pathlib import Path

_ENV = setup.SharedEnv("core", [], [], [], [])


def _write_env(env_dir: Path, version: str) -> None:
    entrypoint = env_dir.parent.parent / "bin" / "core"
    (env_dir / "bin").mkdir(parents=True)
    (env_dir / "bin" / "python").write_text(
        f'#!/bin/sh\n[ "$1" = -P ] && exec {sys.executable} "$@"\nexec /bin/sh "$@"\n'
    )
    (env_dir / "bin" / "python").chmod(0o755)
    (env_dir / "bin" / "core").write_text(f"#!/bin/sh\necho {version}\n")
    (env_dir / "bin" / "core").chmod(0o755)
    entry = f'{{ name = "core", install-path = "{entrypoint}" }}'
    (env_dir / "uv-receipt.toml").write_text(
        f"[tool]\nentrypoints = [\n    {entry},\n]\n"
    )


def _install(tmp_path: Path) -> tuple[Path, Path]:
    """Return a tool env and its public script, linked as uv links it."""
    env_dir, entrypoint = tmp_path / "uv-tools" / "core", tmp_path / "bin" / "core"
    _write_env(env_dir, "old")
    entrypoint.parent.mkdir()
    entrypoint.symlink_to(env_dir / "bin" / "core")
    return env_dir, entrypoint


def _run(script: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([script], capture_output=True, text=True, check=False)


@pytest.mark.real_io
def test_scripts_run_the_saved_copy_until_the_update_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    copy = tmp_path / ".uv-tools-last-good" / "core"
    monkeypatch.setattr(setup, "_uv_tools_dir", lambda: env_dir.parent)
    with setup._last_good(_ENV, dry_run=False) as keep:
        keep()
        shutil.rmtree(env_dir)
        during = _run(entrypoint)
        _write_env(env_dir, "new")

    assert during.stdout == "old\n"
    assert entrypoint.resolve() == (env_dir / "bin" / "core").resolve()
    assert (copy / "bin" / "core").is_file()


def test_an_env_that_lost_a_script_the_saved_copy_runs_is_broken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    shutil.copytree(env_dir, tmp_path / "copy", symlinks=True)
    last_good.run_scripts_from(env_dir, tmp_path / "copy")
    (env_dir / "bin" / "core").unlink()
    monkeypatch.setattr(setup, "_startup_problem", lambda env: None)

    assert setup._env_problem(_ENV, env_dir) == f"{entrypoint} is missing"


@pytest.mark.real_io
def test_the_recover_script_restores_the_env_and_its_links(tmp_path: Path) -> None:
    env_dir, entrypoint = _install(tmp_path)
    shutil.copytree(env_dir, tmp_path / "copy", symlinks=True)
    last_good.write_recover_script(env_dir, tmp_path / "copy")
    shutil.rmtree(env_dir)
    entrypoint.unlink()

    recover = _run(entrypoint.with_name("llm-prompts-recover"))

    assert recover.returncode == 0, recover.stderr
    assert _run(entrypoint).stdout == "old\n"


@pytest.mark.real_io
def test_the_recover_script_leaves_the_env_to_a_running_update(tmp_path: Path) -> None:
    env_dir, entrypoint = _install(tmp_path)
    shutil.copytree(env_dir, tmp_path / "copy", symlinks=True)
    last_good.write_recover_script(env_dir, tmp_path / "copy")

    with auto_update.lock():
        recover = _run(entrypoint.with_name("llm-prompts-recover"))

    assert recover.returncode != 0
    assert (tmp_path / "copy").is_dir()


@pytest.mark.real_io
def test_scripts_run_the_saved_copy_while_uv_rebuilds_the_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    receipt = env_dir / "uv-receipt.toml"
    during = tmp_path / "during"
    uv = (
        "import pathlib, subprocess, tomllib\n"
        f"receipt = pathlib.Path({str(receipt)!r})\n"
        "for e in tomllib.loads(receipt.read_text())['tool'].get('entrypoints', []):\n"
        "    pathlib.Path(e['install-path']).unlink(missing_ok=True)\n"
        f"run = subprocess.run(['sh', '-c', {str(entrypoint)!r}],"
        " capture_output=True)\n"
        f"pathlib.Path({str(during)!r}).write_bytes(run.stdout or run.stderr)\n"
        f"receipt.write_text({receipt.read_text()!r})\n"
    )
    monkeypatch.setattr(setup, "_uv_tools_dir", lambda: env_dir.parent)
    with setup._last_good(_ENV, dry_run=False):
        last_good.run_keeping_scripts(env_dir, [sys.executable, "-c", uv])

    assert during.read_text() == "old\n"
    assert entrypoint.resolve() == (env_dir / "bin" / "core").resolve()


@pytest.mark.real_io
def test_a_failed_full_install_keeps_the_scripts_in_the_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    env = _ENV._replace(install_cmd=["false"])
    monkeypatch.setattr(setup, "_uv_tools_dir", lambda: env_dir.parent)
    with setup._last_good(env, dry_run=False):
        setup._run_install(env, {})

    assert last_good.entrypoint_paths(env_dir) == [entrypoint]


@pytest.mark.real_io
def test_an_update_that_leaves_a_script_missing_restores_the_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    monkeypatch.setattr(setup, "_uv_tools_dir", lambda: env_dir.parent)
    with pytest.raises(ExitReason), setup._last_good(_ENV, dry_run=False):
        (env_dir / "bin" / "core").unlink()

    assert _run(entrypoint).stdout == "old\n"


@pytest.mark.real_io
def test_the_recover_script_refuses_to_run_without_the_update_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    shutil.copytree(env_dir, tmp_path / "copy", symlinks=True)
    (tmp_path / "file").touch()
    monkeypatch.setattr(auto_update, "lock_path", lambda: tmp_path / "file" / "lock")
    last_good.write_recover_script(env_dir, tmp_path / "copy")

    recover = _run(entrypoint.with_name("llm-prompts-recover"))

    assert recover.returncode != 0
    assert (tmp_path / "copy").is_dir()


@pytest.mark.real_io
def test_the_recover_script_fails_when_it_cannot_link_a_script(tmp_path: Path) -> None:
    env_dir, entrypoint = _install(tmp_path)
    shutil.copytree(env_dir, tmp_path / "copy", symlinks=True)
    last_good.write_recover_script(env_dir, tmp_path / "copy")
    entrypoint.unlink()
    entrypoint.mkdir()
    (entrypoint / "core").mkdir()

    recover = _run(entrypoint.with_name("llm-prompts-recover"))

    assert recover.returncode != 0


@pytest.mark.real_io
def test_a_restore_keeps_the_saved_copy_for_scripts_still_running_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, _ = _install(tmp_path)
    copy = tmp_path / ".uv-tools-last-good" / "core"
    monkeypatch.setattr(setup, "_uv_tools_dir", lambda: env_dir.parent)
    with pytest.raises(ExitReason), setup._last_good(_ENV, dry_run=False):
        (env_dir / "bin" / "core").unlink()

    assert (copy / "bin" / "core").is_file()


@pytest.mark.real_io
def test_a_restore_that_cannot_copy_the_saved_env_moves_it_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    monkeypatch.setattr(setup, "_uv_tools_dir", lambda: env_dir.parent)

    def break_env_and_copies() -> None:
        (env_dir / "bin" / "core").unlink()
        monkeypatch.setattr(shutil, "copytree", lambda *args, **kwargs: _no_inodes())

    with pytest.raises(ExitReason), setup._last_good(_ENV, dry_run=False):
        break_env_and_copies()

    assert entrypoint.resolve() == (env_dir / "bin" / "core").resolve()
    assert _run(entrypoint).stdout == "old\n"


def _no_inodes() -> None:
    raise OSError(28, "No space left on device")


@pytest.mark.real_io
def test_an_update_whose_scripts_still_run_the_saved_copy_restores_the_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    monkeypatch.setattr(setup, "_uv_tools_dir", lambda: env_dir.parent)
    monkeypatch.setattr(setup, "_startup_problem", lambda env: None)

    def update_and_block_the_relink() -> None:
        (entrypoint.with_name(".core.partial") / "core").mkdir(parents=True)
        shutil.rmtree(env_dir)
        _write_env(env_dir, "new")

    with pytest.raises(ExitReason), setup._last_good(_ENV, dry_run=False):
        update_and_block_the_relink()


@pytest.mark.real_io
def test_the_recover_script_fails_when_a_script_path_is_a_directory(
    tmp_path: Path,
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    shutil.copytree(env_dir, tmp_path / "copy", symlinks=True)
    last_good.write_recover_script(env_dir, tmp_path / "copy")
    entrypoint.unlink()
    entrypoint.mkdir()

    recover = _run(entrypoint.with_name("llm-prompts-recover"))

    assert recover.returncode != 0


@pytest.mark.real_io
def test_a_restore_that_cannot_link_the_scripts_back_keeps_the_way_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    copy = tmp_path / ".uv-tools-last-good" / "core"
    monkeypatch.setattr(setup, "_uv_tools_dir", lambda: env_dir.parent)
    monkeypatch.setattr(setup, "_startup_problem", lambda env: None)

    def break_env_and_block_the_relink() -> None:
        (entrypoint.with_name(".core.partial") / "core").mkdir(parents=True)
        (env_dir / "bin" / "core").unlink()

    with pytest.raises(ExitReason), setup._last_good(_ENV, dry_run=False):
        break_env_and_block_the_relink()

    assert last_good.in_use_path(copy).exists()
    assert "restored the previous env" not in capsys.readouterr().err


@pytest.mark.real_io
def test_a_restore_that_leaves_a_script_missing_keeps_the_recover_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    monkeypatch.setattr(setup, "_uv_tools_dir", lambda: env_dir.parent)
    monkeypatch.setattr(setup, "_startup_problem", lambda env: None)

    def drop_the_script_and_block_the_relink() -> None:
        (entrypoint.with_name(".core.partial") / "core").mkdir(parents=True)
        entrypoint.unlink()
        (env_dir / "bin" / "core").unlink()

    with pytest.raises(ExitReason), setup._last_good(_ENV, dry_run=False):
        drop_the_script_and_block_the_relink()

    assert entrypoint.with_name("llm-prompts-recover").exists()


@pytest.mark.real_io
def test_the_recover_script_relinks_an_env_it_already_restored(tmp_path: Path) -> None:
    env_dir, entrypoint = _install(tmp_path)
    shutil.copytree(env_dir, tmp_path / "copy", symlinks=True)
    last_good.write_recover_script(env_dir, tmp_path / "copy")
    shutil.rmtree(env_dir)
    (tmp_path / "copy").rename(env_dir)
    entrypoint.unlink()

    recover = _run(entrypoint.with_name("llm-prompts-recover"))

    assert recover.returncode == 0, recover.stderr
    assert _run(entrypoint).stdout == "old\n"


@pytest.mark.real_io
def test_the_recover_script_fails_when_the_env_lacks_a_script(tmp_path: Path) -> None:
    env_dir, entrypoint = _install(tmp_path)
    (env_dir / "bin" / "core").unlink()
    shutil.copytree(env_dir, tmp_path / "copy", symlinks=True)
    last_good.write_recover_script(env_dir, tmp_path / "copy")

    recover = _run(entrypoint.with_name("llm-prompts-recover"))

    assert recover.returncode != 0


def test_rewriting_the_recover_script_never_edits_the_file_in_place(
    tmp_path: Path,
) -> None:
    env_dir, entrypoint = _install(tmp_path)
    recover = entrypoint.with_name("llm-prompts-recover")
    last_good.write_recover_script(env_dir, tmp_path / "copy")
    inode = recover.stat().st_ino
    reader = recover.open(encoding="utf-8")

    last_good.write_recover_script(env_dir, tmp_path / "copy")

    assert recover.stat().st_ino != inode
    assert reader.read().startswith("#!/bin/sh")
    assert recover.stat().st_mode & 0o777 == 0o755


def test_a_new_recover_script_is_executable_when_it_appears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir, _ = _install(tmp_path)
    modes: list[int] = []
    path_class = type(tmp_path)
    replace = path_class.replace

    def spy(self: Path, target: Path) -> Path:
        modes.append(self.stat().st_mode & 0o777)
        return replace(self, target)

    monkeypatch.setattr(path_class, "replace", spy)

    last_good.write_recover_script(env_dir, tmp_path / "copy")

    assert modes == [0o755]
