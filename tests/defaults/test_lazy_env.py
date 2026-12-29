"""Environment a hook child inherits is read per call, not when a module is imported."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from llm_prompts.git import worktrees
from llm_prompts.github import ready_wait
from llm_prompts.guards.push import leak_names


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
