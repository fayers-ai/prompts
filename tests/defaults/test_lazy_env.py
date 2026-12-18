"""Environment a hook child inherits is read per call, not when a module is imported."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from llm_prompts.git import worktrees
from llm_prompts.github import ready_wait
from llm_prompts.guards import artifact_text
from llm_prompts.guards.push import leak_names
from llm_prompts.guards.tools import tool_guards


def _fake(directory: Path, name: str) -> Path:
    """Put an executable ``name`` alone on a new PATH dir."""
    tool = directory / name
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    return tool


@pytest.fixture
def only_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    return bin_dir


def _first_arg(run: MagicMock) -> str:
    return str(run.call_args.args[0][0])


def test_worktrees_git_follows_path(only_path: Path) -> None:
    tool = _fake(only_path, "git")
    with patch("subprocess.run") as run:
        run.return_value.returncode = 1
        worktrees._git_paths(Path(), "--git-dir")
    assert _first_arg(run) == str(tool)


def test_leak_names_git_follows_path(only_path: Path, tmp_path: Path) -> None:
    tool = _fake(only_path, "git")
    with patch("subprocess.run") as run:
        run.return_value.returncode = 1
        leak_names._lines(tmp_path, "log")
    assert _first_arg(run) == str(tool)


def test_ready_wait_git_follows_path(only_path: Path, tmp_path: Path) -> None:
    tool = _fake(only_path, "git")
    with patch("subprocess.run") as run:
        run.return_value.stdout = "x"
        ready_wait._fetch(tmp_path, "url", "ref")
    assert _first_arg(run) == str(tool)


def test_ready_wait_gh_follows_path(only_path: Path) -> None:
    tool = _fake(only_path, "gh")
    with (
        patch.object(ready_wait, "unresolved_threads", return_value=[]),
        patch("subprocess.run") as run,
    ):
        ready_wait.thread_blockers("octo/widgets", 7)
    assert _first_arg(run) == str(tool)


def test_shared_temp_dirs_follow_tmpdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    command = f"git commit -F {tmp_path}/msg"
    assert artifact_text.shared_temp_files(command, str(tmp_path)) == [
        f"{tmp_path}/msg"
    ]


def test_scratch_dir_follows_tmpdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    assert tool_guards._scratch_dir() == tmp_path.resolve()


def test_scratch_dir_follows_tmpdir_after_first_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    monkeypatch.setenv("TMPDIR", str(first))
    assert tool_guards._scratch_dir() == first.resolve()
    monkeypatch.setenv("TMPDIR", str(second))
    assert tool_guards._scratch_dir() == second.resolve()
