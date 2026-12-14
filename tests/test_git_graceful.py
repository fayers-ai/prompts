"""A git call that times out must leave no stale index.lock."""

from __future__ import annotations

import os
import signal
import subprocess
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from llm_prompts.git import graceful, main_sync

if TYPE_CHECKING:
    from pathlib import Path


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.mark.real_io
def test_timed_out_commit_leaves_no_index_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexec sleep 20\n")
    hook.chmod(0o755)
    (repo / "file").write_text("x")
    _git(repo, "add", "file")
    monkeypatch.setattr(main_sync, "GIT_TIMEOUT", 1)

    result = main_sync.run_git(repo, "commit", "-a", "-m", "x")

    assert result.returncode == main_sync.GIT_TIMED_OUT
    assert not (repo / ".git" / "index.lock").exists()


@pytest.mark.real_io
def test_timed_out_pull_leaves_no_index_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    _git(upstream, "init", "-b", "main")
    _git(upstream, "config", "user.email", "t@example.com")
    _git(upstream, "config", "user.name", "t")
    (upstream / "a").write_text("a")
    _git(upstream, "add", "a")
    _git(upstream, "commit", "-m", "a")
    repo = tmp_path / "repo"
    subprocess.run(
        ["git", "clone", str(upstream), str(repo)], check=True, capture_output=True
    )
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (upstream / "b").write_text("b")
    _git(upstream, "add", "b")
    _git(upstream, "commit", "-m", "b")
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text("b filter=slow\n")
    _git(repo, "config", "filter.slow.smudge", "sleep 20; cat")
    monkeypatch.setattr(main_sync, "GIT_TIMEOUT", 1)

    main_sync.run_git(repo, "pull", "--ff-only")

    assert not (repo / ".git" / "index.lock").exists()


def test_permission_error_from_killpg_means_group_exited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def deny(pid: int, sig: int) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "killpg", deny)
    process = SimpleNamespace(pid=1)

    assert not graceful._group_alive(process)  # type: ignore[arg-type]
    graceful._signal_group(process, signal.SIGTERM)  # type: ignore[arg-type]
